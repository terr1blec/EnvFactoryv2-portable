"""
CloudFront CDN Environment
Models the AWS CloudFront content delivery network.
"""
import re
import json
import copy
import random
import string
from typing import Dict, List, Optional, Any, Tuple, Set
from pydantic import BaseModel, Field, field_validator, model_validator
from datetime import datetime, timezone

from src.utils.decorator import tool

# ============================================================
# Database Schema
# ============================================================

VALID_ERROR_CODES = [400, 403, 404, 405, 414, 416, 500, 502, 503, 504]
VALID_RESPONSE_CODES = [200, 400, 403, 404, 500]
VALID_HTTP_VERSIONS = ["http1.1", "http2", "http3", "http2and3"]
VALID_PRICE_CLASSES = ["PriceClass_100", "PriceClass_200", "PriceClass_All"]
VALID_PROTOCOL_POLICIES = ["allow-all", "https-only", "redirect-to-https"]
VALID_SSL_PROTOCOLS = ["SSLv3", "TLSv1", "TLSv1.1", "TLSv1.2"]
VALID_VIEWER_PROTOCOL_VERSIONS = [
    "SSLv3", "TLSv1", "TLSv1_2016", "TLSv1.1_2016", "TLSv1.2_2018",
    "TLSv1.2_2019", "TLSv1.2_2021", "TLSv1.2_2025", "TLSv1.3_2025"
]
VALID_FAILOVER_CODES = [400, 403, 404, 416, 500, 502, 503, 504]
VALID_HTTP_METHODS = ["GET", "HEAD", "OPTIONS", "PUT", "PATCH", "POST", "DELETE"]
VALID_CERT_SOURCES = ["cloudfront", "acm", "iam"]
VALID_SSL_SUPPORT = ["sni-only", "vip", "static-ip"]
VALID_GEO_TYPES = ["none", "whitelist", "blacklist"]
VALID_SELECTION_CRITERIA = ["default", "media-quality-based"]
DISTRIBUTION_QUOTA = 500
ORIGIN_QUOTA = 100
CACHE_BEHAVIOR_QUOTA = 75
ORIGIN_GROUP_QUOTA = 10
ALIAS_QUOTA = 100
INVALIDATION_PATH_QUOTA = 150


class Distribution(BaseModel):
    """A CloudFront distribution that defines content caching and delivery."""
    distribution_id: str = Field(..., description="Auto-generated unique identifier, format E followed by 13 alphanumeric characters.")
    arn: str = Field(..., description="Amazon Resource Name.")
    caller_reference: str = Field(..., description="Unique idempotency token (1-128 chars).")
    domain_name: str = Field(..., description="Auto-generated CloudFront domain, e.g. d111111abcdef8.cloudfront.net.")
    status: str = Field(default="InProgress", description="Deployment status: 'InProgress' or 'Deployed'.")
    enabled: bool = Field(default=True, description="Whether the distribution is enabled and serving requests.")
    comment: str = Field(default="", description="Description (max 128 chars).")
    default_root_object: str = Field(default="", description="Default object for root URL, e.g. 'index.html'.")
    http_version: str = Field(default="http2", description="HTTP versions supported.")
    is_ipv6_enabled: bool = Field(default=True, description="Whether to respond to IPv6 DNS requests.")
    price_class: str = Field(default="PriceClass_All", description="Price class determining edge locations.")
    web_acl_id: Optional[str] = Field(default=None, description="Optional WAF web ACL identifier.")
    etag: str = Field(..., description="Auto-generated version identifier for concurrency control.")
    in_progress_invalidation_batches: int = Field(default=0, ge=0, description="Count of ongoing invalidation requests.")
    last_modified_time: str = Field(..., description="ISO 8601 timestamp of the last modification.")
    created_at: str = Field(..., description="ISO 8601 timestamp of distribution creation.")

    @field_validator("comment")
    @classmethod
    def comment_max_length(cls, v: str) -> str:
        if len(v) > 128:
            raise ValueError("Comment must be at most 128 characters")
        return v

    @field_validator("default_root_object")
    @classmethod
    def root_object_no_leading_slash(cls, v: str) -> str:
        if v.startswith("/"):
            raise ValueError("default_root_object must not start with '/'")
        return v

    @field_validator("http_version")
    @classmethod
    def valid_http_version(cls, v: str) -> str:
        if v not in VALID_HTTP_VERSIONS:
            raise ValueError(f"Invalid http_version: {v}. Must be one of {VALID_HTTP_VERSIONS}")
        return v

    @field_validator("price_class")
    @classmethod
    def valid_price_class(cls, v: str) -> str:
        if v not in VALID_PRICE_CLASSES:
            raise ValueError(f"Invalid price_class: {v}. Must be one of {VALID_PRICE_CLASSES}")
        return v

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str) -> str:
        if v not in ("InProgress", "Deployed"):
            raise ValueError("Status must be 'InProgress' or 'Deployed'")
        return v


class Origin(BaseModel):
    """An origin server that CloudFront fetches content from."""
    origin_id: str = Field(..., description="Unique logical identifier (1-64 chars).")
    distribution_id: str = Field(..., description="Parent distribution ID.")
    domain_name: str = Field(..., description="Origin server domain name.")
    origin_path: str = Field(default="", description="Optional path prefix. Must start with '/' if set.")
    connection_attempts: int = Field(default=3, ge=1, le=3, description="Number of connection attempts (1-3).")
    connection_timeout: int = Field(default=10, ge=1, le=10, description="Connection timeout in seconds (1-10).")
    read_timeout: int = Field(default=60, ge=1, le=120, description="Read timeout in seconds (1-120).")
    origin_shield_enabled: bool = Field(default=False, description="Whether Origin Shield regional caching is enabled.")
    origin_shield_region: Optional[str] = Field(default=None, description="AWS region code for Origin Shield.")
    custom_origin_config: Optional[dict] = Field(default=None, description="Configuration for custom HTTP/S origins.")
    s3_origin_config: Optional[dict] = Field(default=None, description="Configuration for S3 bucket origins.")
    created_at: str = Field(..., description="ISO 8601 creation timestamp.")

    @field_validator("origin_id")
    @classmethod
    def origin_id_length(cls, v: str) -> str:
        if not (1 <= len(v) <= 64):
            raise ValueError("origin_id must be 1-64 characters")
        return v

    @field_validator("origin_path")
    @classmethod
    def origin_path_format(cls, v: str) -> str:
        if v and not v.startswith("/"):
            raise ValueError("origin_path must start with '/' if set")
        return v


class CacheBehavior(BaseModel):
    """A path-based cache behavior that determines how requests are handled."""
    cache_behavior_id: str = Field(..., description="Auto-generated unique identifier.")
    distribution_id: str = Field(..., description="Parent distribution ID.")
    path_pattern: str = Field(..., description="URL path pattern (e.g. '/images/*').")
    target_origin_id: str = Field(..., description="Origin ID to route matching requests to.")
    viewer_protocol_policy: str = Field(default="redirect-to-https", description="Protocol viewers must use.")
    allowed_methods: List[str] = Field(default=["GET", "HEAD"], description="HTTP methods to forward.")
    cached_methods: List[str] = Field(default=["GET", "HEAD"], description="Methods eligible for caching.")
    compress: bool = Field(default=False, description="Enable automatic gzip/brotli compression.")
    default_ttl: int = Field(default=86400, ge=0, le=31536000, description="Default TTL in seconds.")
    min_ttl: int = Field(default=0, ge=0, le=31536000, description="Minimum TTL in seconds.")
    max_ttl: int = Field(default=31536000, ge=0, le=31536000, description="Maximum TTL in seconds.")
    smooth_streaming: bool = Field(default=False, description="Enable Smooth Streaming for Microsoft formats.")
    field_level_encryption_id: str = Field(default="", description="Optional field-level encryption configuration ID.")
    response_headers_policy_id: str = Field(default="", description="Optional response headers policy ID.")
    trusted_key_groups: List[str] = Field(default=[], description="List of key group IDs for signed URL/Cookie verification.")
    is_default: bool = Field(default=False, description="Whether this is the default cache behavior.")

    @field_validator("viewer_protocol_policy")
    @classmethod
    def valid_protocol_policy(cls, v: str) -> str:
        if v not in VALID_PROTOCOL_POLICIES:
            raise ValueError(f"Invalid viewer_protocol_policy: {v}")
        return v

    @field_validator("allowed_methods")
    @classmethod
    def valid_allowed_methods(cls, v: List[str]) -> List[str]:
        for m in v:
            if m not in VALID_HTTP_METHODS:
                raise ValueError(f"Invalid HTTP method: {m}")
        return v

    @field_validator("cached_methods")
    @classmethod
    def valid_cached_methods(cls, v: List[str]) -> List[str]:
        for m in v:
            if m not in VALID_HTTP_METHODS:
                raise ValueError(f"Invalid HTTP method: {m}")
        return v

    @field_validator("trusted_key_groups")
    @classmethod
    def max_key_groups(cls, v: List[str]) -> List[str]:
        if len(v) > 4:
            raise ValueError("Maximum 4 trusted key groups allowed")
        return v


class OriginGroup(BaseModel):
    """An origin failover group for high availability."""
    origin_group_id: str = Field(..., description="Auto-generated unique identifier.")
    distribution_id: str = Field(..., description="Parent distribution ID.")
    origin_group_name: str = Field(..., description="Logical name (1-64 chars), unique within distribution.")
    primary_origin_id: str = Field(..., description="ID of the primary origin in the failover pair.")
    secondary_origin_id: str = Field(..., description="ID of the secondary origin. Must differ from the primary.")
    failover_status_codes: List[int] = Field(default=[500, 502, 503, 504], description="HTTP status codes that trigger failover.")
    selection_criteria: str = Field(default="default", description="Origin selection method.")

    @field_validator("origin_group_name")
    @classmethod
    def group_name_length(cls, v: str) -> str:
        if not (1 <= len(v) <= 64):
            raise ValueError("origin_group_name must be 1-64 characters")
        return v

    @field_validator("failover_status_codes")
    @classmethod
    def valid_failover_codes(cls, v: List[int]) -> List[int]:
        for code in v:
            if code not in VALID_FAILOVER_CODES:
                raise ValueError(f"Invalid failover status code: {code}")
        return v

    @field_validator("selection_criteria")
    @classmethod
    def valid_selection(cls, v: str) -> str:
        if v not in VALID_SELECTION_CRITERIA:
            raise ValueError(f"Invalid selection_criteria: {v}")
        return v


class ViewerCertificate(BaseModel):
    """SSL/TLS certificate configuration for a distribution."""
    distribution_id: str = Field(..., description="Parent distribution ID.")
    certificate_source: str = Field(default="cloudfront", description="Source of the certificate.")
    acm_certificate_arn: Optional[str] = Field(default=None, description="ARN of the ACM certificate.")
    iam_certificate_id: Optional[str] = Field(default=None, description="ID of the IAM certificate.")
    cloudfront_default_certificate: bool = Field(default=True, description="Use CloudFront default certificate.")
    ssl_support_method: str = Field(default="sni-only", description="How viewers connect via HTTPS.")
    minimum_protocol_version: str = Field(default="TLSv1.2_2021", description="Minimum SSL/TLS protocol version.")
    certificate: str = Field(default="", description="Deprecated legacy field.")

    @field_validator("certificate_source")
    @classmethod
    def valid_cert_source(cls, v: str) -> str:
        if v not in VALID_CERT_SOURCES:
            raise ValueError(f"Invalid certificate_source: {v}")
        return v

    @field_validator("ssl_support_method")
    @classmethod
    def valid_ssl_support(cls, v: str) -> str:
        if v not in VALID_SSL_SUPPORT:
            raise ValueError(f"Invalid ssl_support_method: {v}")
        return v

    @field_validator("minimum_protocol_version")
    @classmethod
    def valid_protocol_version(cls, v: str) -> str:
        if v not in VALID_VIEWER_PROTOCOL_VERSIONS:
            raise ValueError(f"Invalid minimum_protocol_version: {v}")
        return v


class GeoRestriction(BaseModel):
    """Geo-restriction configuration for a distribution."""
    distribution_id: str = Field(..., description="Parent distribution ID.")
    restriction_type: str = Field(default="none", description="Type of geo restriction.")
    locations: List[str] = Field(default=[], description="ISO 3166-1 alpha-2 country codes.")

    @field_validator("restriction_type")
    @classmethod
    def valid_restriction_type(cls, v: str) -> str:
        if v not in VALID_GEO_TYPES:
            raise ValueError(f"Invalid restriction_type: {v}")
        return v

    @field_validator("locations")
    @classmethod
    def valid_locations(cls, v: List[str]) -> List[str]:
        for loc in v:
            if not re.match(r"^[A-Z]{2}$", loc):
                raise ValueError(f"Invalid location code: {loc}. Must be uppercase ISO 3166-1 alpha-2.")
        return v


class CustomErrorResponse(BaseModel):
    """Custom error response configuration."""
    error_code: int = Field(..., description="HTTP status code to handle.")
    distribution_id: str = Field(..., description="Parent distribution ID.")
    response_page_path: Optional[str] = Field(default=None, description="Path to the custom error page.")
    response_code: Optional[int] = Field(default=None, description="HTTP status code returned to viewer.")
    error_caching_min_ttl: int = Field(default=300, ge=0, le=31536000, description="Minimum seconds to cache this error response.")

    @field_validator("error_code")
    @classmethod
    def valid_error_code(cls, v: int) -> int:
        if v not in VALID_ERROR_CODES:
            raise ValueError(f"Invalid error_code: {v}. Must be one of {VALID_ERROR_CODES}")
        return v

    @field_validator("response_code")
    @classmethod
    def valid_response_code(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v not in VALID_RESPONSE_CODES:
            raise ValueError(f"Invalid response_code: {v}. Must be one of {VALID_RESPONSE_CODES}")
        return v

    @field_validator("response_page_path")
    @classmethod
    def path_starts_with_slash(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.startswith("/"):
            raise ValueError("response_page_path must start with '/'")
        return v


class Alias(BaseModel):
    """An alternate domain name (CNAME) for a distribution."""
    distribution_id: str = Field(..., description="Parent distribution ID.")
    cname: str = Field(..., description="Alternate domain name (CNAME).")


class Invalidation(BaseModel):
    """A cache invalidation request."""
    invalidation_id: str = Field(..., description="Auto-generated unique identifier.")
    distribution_id: str = Field(..., description="Parent distribution ID.")
    caller_reference: str = Field(..., description="Unique idempotency token (1-128 chars).")
    paths: List[str] = Field(..., description="List of object paths to invalidate.")
    status: str = Field(default="InProgress", description="Processing status: 'InProgress' or 'Completed'.")
    create_time: str = Field(..., description="ISO 8601 creation timestamp.")

    @field_validator("paths")
    @classmethod
    def valid_paths(cls, v: List[str]) -> List[str]:
        if len(v) > 150:
            raise ValueError("Maximum 150 paths per invalidation request")
        for p in v:
            if not p.startswith("/"):
                raise ValueError(f"Path must start with '/': {p}")
            if len(p.encode("utf-8")) > 8192:
                raise ValueError(f"Path exceeds 8192 bytes: {p}")
        wildcards = [p for p in v if "*" in p]
        if len(wildcards) > 1:
            raise ValueError("Only 1 wildcard path allowed per invalidation")
        return v

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: str) -> str:
        if v not in ("InProgress", "Completed"):
            raise ValueError("Status must be 'InProgress' or 'Completed'")
        return v


DATABASE_SCHEMA = [
    Distribution,
    Origin,
    CacheBehavior,
    OriginGroup,
    ViewerCertificate,
    GeoRestriction,
    CustomErrorResponse,
    Alias,
    Invalidation,
]


class CloudFrontCDNScenario(BaseModel):
    """Top-level scenario model holding the full CloudFront CDN state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO 8601 string.")
    distributions: Dict[str, Distribution] = Field(default={}, description="Distributions keyed by distribution_id.")
    origins: Dict[str, Origin] = Field(default={}, description="Origins keyed by 'dist_id:origin_id'.")
    cache_behaviors: Dict[str, CacheBehavior] = Field(default={}, description="Cache behaviors keyed by 'dist_id:cb_id'.")
    origin_groups: Dict[str, OriginGroup] = Field(default={}, description="Origin groups keyed by 'dist_id:og_id'.")
    viewer_certificates: Dict[str, ViewerCertificate] = Field(default={}, description="Viewer certificates keyed by distribution_id.")
    geo_restrictions: Dict[str, GeoRestriction] = Field(default={}, description="Geo restrictions keyed by distribution_id.")
    custom_error_responses: Dict[str, CustomErrorResponse] = Field(default={}, description="Custom error responses keyed by 'dist_id:error_code'.")
    aliases: Dict[str, Alias] = Field(default={}, description="Aliases keyed by 'dist_id:cname'.")
    invalidations: Dict[str, Invalidation] = Field(default={}, description="Invalidations keyed by 'dist_id:inv_id'.")
    used_caller_references: Dict[str, str] = Field(default={}, description="Caller reference to distribution_id mapping.")
    caller_reference_configs: Dict[str, str] = Field(default={}, description="Caller reference to config hash mapping for idempotency.")
    used_cnames: Dict[str, str] = Field(default={}, description="CNAME to distribution_id mapping.")
    pending_deployments: Dict[str, int] = Field(default={}, description="Distribution IDs pending deployment with remaining ticks.")
    pending_invalidations: Dict[str, int] = Field(default={}, description="Invalidation IDs pending completion with remaining ticks.")
    last_wildcard_invalidation_time: Optional[str] = Field(default=None, description="Timestamp of the last wildcard invalidation for rate limiting.")
    distribution_counter: int = Field(default=0, ge=0, description="Counter for generating distribution IDs.")


# ============================================================
# Environment Class
# ============================================================

class CloudFrontCDN:
    """AWS CloudFront CDN environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CloudFrontCDNScenario(**config)

    def _now(self) -> str:
        """Return the current time ISO string."""
        return self.config.current_time

    def _advance_time(self) -> str:
        """Advance the current time by one second and return the new timestamp."""
        dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
        dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
        dt = dt + __import__("datetime").timedelta(seconds=1)
        new_time = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.config.current_time = new_time
        return new_time

    def _generate_id(self, prefix: str, length: int) -> str:
        """Generate a random alphanumeric ID with the given prefix and length."""
        chars = string.ascii_uppercase + string.digits
        random_part = "".join(random.choices(chars, k=length))
        return f"{prefix}{random_part}"

    def _generate_distribution_id(self) -> str:
        """Generate a unique distribution ID (E + 13 alphanumeric)."""
        return self._generate_id("E", 13)

    def _generate_domain_name(self) -> str:
        """Generate a CloudFront domain name."""
        chars = string.ascii_lowercase + string.digits
        return "d" + "".join(random.choices(chars, k=12)) + ".cloudfront.net"

    def _generate_arn(self, dist_id: str) -> str:
        """Generate an ARN for a distribution."""
        return f"arn:aws:cloudfront::123456789012:distribution/{dist_id}"

    def _generate_etag(self) -> str:
        """Generate an ETag value."""
        return self._generate_id("ETAG", 20)

    def _generate_invalidation_id(self) -> str:
        """Generate an invalidation ID."""
        return self._generate_id("I", 13)

    def _generate_cache_behavior_id(self) -> str:
        """Generate a cache behavior ID."""
        return self._generate_id("CB", 12)

    def _generate_origin_group_id(self) -> str:
        """Generate an origin group ID."""
        return self._generate_id("OG", 12)

    def _origin_key(self, dist_id: str, origin_id: str) -> str:
        return f"{dist_id}:{origin_id}"

    def _cb_key(self, dist_id: str, cb_id: str) -> str:
        return f"{dist_id}:{cb_id}"

    def _og_key(self, dist_id: str, og_id: str) -> str:
        return f"{dist_id}:{og_id}"

    def _cer_key(self, dist_id: str, error_code: int) -> str:
        return f"{dist_id}:{error_code}"

    def _alias_key(self, dist_id: str, cname: str) -> str:
        return f"{dist_id}:{cname}"

    def _inv_key(self, dist_id: str, inv_id: str) -> str:
        return f"{dist_id}:{inv_id}"

    def _process_pending(self) -> None:
        """Process pending deployments and invalidations. Advances time."""
        self._advance_time()

        # Process pending deployments
        completed_dists = []
        for dist_id, remaining in self.config.pending_deployments.items():
            if remaining <= 1:
                if dist_id in self.config.distributions:
                    self.config.distributions[dist_id].status = "Deployed"
                completed_dists.append(dist_id)
            else:
                self.config.pending_deployments[dist_id] = remaining - 1
        for dist_id in completed_dists:
            del self.config.pending_deployments[dist_id]

        # Process pending invalidations
        completed_invs = []
        for inv_key, remaining in self.config.pending_invalidations.items():
            if remaining <= 1:
                if inv_key in self.config.invalidations:
                    self.config.invalidations[inv_key].status = "Completed"
                    # Decrement in_progress_invalidation_batches
                    dist_id = inv_key.split(":")[0]
                    if dist_id in self.config.distributions:
                        d = self.config.distributions[dist_id]
                        d.in_progress_invalidation_batches = max(0, d.in_progress_invalidation_batches - 1)
                completed_invs.append(inv_key)
            else:
                self.config.pending_invalidations[inv_key] = remaining - 1
        for inv_key in completed_invs:
            del self.config.pending_invalidations[inv_key]

    def _validate_origin_dict(self, origin_dict: dict, require_origin_id: bool = True) -> None:
        """Validate an origin configuration dict."""
        if require_origin_id and ("origin_id" not in origin_dict or not origin_dict["origin_id"]):
            raise ValueError("Each origin must have an 'origin_id'")
        if "domain_name" not in origin_dict or not origin_dict["domain_name"]:
            raise ValueError("Each origin must have a 'domain_name'")
        if "custom_origin_config" in origin_dict and origin_dict["custom_origin_config"] is not None:
            if "s3_origin_config" in origin_dict and origin_dict["s3_origin_config"] is not None:
                raise ValueError("custom_origin_config and s3_origin_config are mutually exclusive")
        if "origin_path" in origin_dict and origin_dict["origin_path"]:
            if not origin_dict["origin_path"].startswith("/"):
                raise ValueError("origin_path must start with '/'")
        if "connection_attempts" in origin_dict:
            ca = origin_dict["connection_attempts"]
            if not isinstance(ca, int) or ca < 1 or ca > 3:
                raise ValueError("connection_attempts must be between 1 and 3")
        if "connection_timeout" in origin_dict:
            ct = origin_dict["connection_timeout"]
            if not isinstance(ct, int) or ct < 1 or ct > 10:
                raise ValueError("connection_timeout must be between 1 and 10")
        if "read_timeout" in origin_dict:
            rt = origin_dict["read_timeout"]
            if not isinstance(rt, int) or rt < 1 or rt > 120:
                raise ValueError("read_timeout must be between 1 and 120")
        if "origin_shield_enabled" in origin_dict and origin_dict.get("origin_shield_enabled", False):
            if not origin_dict.get("origin_shield_region"):
                raise ValueError("origin_shield_region is required when origin_shield_enabled is True")

    def _validate_cache_behavior_dict(self, cb_dict: dict, valid_origin_ids: Set[str]) -> None:
        """Validate a cache behavior configuration dict against a set of valid origin IDs."""
        if "path_pattern" not in cb_dict:
            raise ValueError("cache_behavior must have a 'path_pattern'")
        target = cb_dict.get("target_origin_id", "")
        if target and target not in valid_origin_ids:
            raise ValueError(f"target_origin_id '{target}' does not exist (valid origins: {valid_origin_ids})")
        if "allowed_methods" in cb_dict:
            for m in cb_dict["allowed_methods"]:
                if m not in VALID_HTTP_METHODS:
                    raise ValueError(f"Invalid HTTP method: {m}")
        if "cached_methods" in cb_dict:
            for m in cb_dict["cached_methods"]:
                if m not in VALID_HTTP_METHODS:
                    raise ValueError(f"Invalid HTTP method: {m}")
        if "viewer_protocol_policy" in cb_dict:
            if cb_dict["viewer_protocol_policy"] not in VALID_PROTOCOL_POLICIES:
                raise ValueError(f"Invalid viewer_protocol_policy")
        # TTL validation
        min_ttl = cb_dict.get("min_ttl", 0)
        default_ttl = cb_dict.get("default_ttl", 86400)
        max_ttl = cb_dict.get("max_ttl", 31536000)
        if not (min_ttl <= default_ttl <= max_ttl):
            raise ValueError("min_ttl <= default_ttl <= max_ttl must hold")

    def _path_matches_pattern(self, path: str, pattern: str) -> bool:
        """Check if a path matches a cache behavior path pattern.
        Supports simple glob patterns with '*' as wildcard."""
        if pattern == "*":
            return True
        if pattern.endswith("/*"):
            prefix = pattern[:-2]
            if path.startswith(prefix):
                return True
        if pattern.endswith("*"):
            prefix = pattern[:-1]
            if path.startswith(prefix):
                return True
        return path == pattern

    def _validate_error_response_path_covered(self, dist_id: str, response_page_path: Optional[str]) -> None:
        """Validate that a custom error response page path is covered by at least one cache behavior."""
        if response_page_path is None:
            return
        covered = False
        for cb_key, cb in self.config.cache_behaviors.items():
            if cb_key.startswith(f"{dist_id}:"):
                if self._path_matches_pattern(response_page_path, cb.path_pattern):
                    covered = True
                    break
        if not covered:
            raise ValueError(
                f"Custom error response page path '{response_page_path}' is not covered by any cache behavior's path pattern"
            )

    def _validate_acm_certificate(self, cert_source: str, acm_arn: Optional[str]) -> None:
        """Validate that an ACM certificate ARN is in us-east-1 region."""
        if cert_source == "acm" and acm_arn:
            if "us-east-1" not in acm_arn:
                raise ValueError(
                    "ACM certificate must be in the us-east-1 region for CloudFront distributions"
                )

    def _origin_exists(self, dist_id: str, origin_id: str) -> bool:
        """Check if an origin exists in a distribution."""
        key = self._origin_key(dist_id, origin_id)
        return key in self.config.origins

    def _get_distribution_or_error(self, dist_id: str) -> Distribution:
        """Get a distribution or raise an error."""
        if dist_id not in self.config.distributions:
            raise ValueError(f"Distribution '{dist_id}' not found")
        return self.config.distributions[dist_id]

    def _get_origin_ids(self, dist_id: str) -> Set[str]:
        """Get all origin IDs for a distribution."""
        origin_ids = set()
        for key, origin in self.config.origins.items():
            if key.startswith(f"{dist_id}:"):
                origin_ids.add(origin.origin_id)
        return origin_ids

    def _normalize_config_for_comparison(self, config: dict) -> str:
        """Normalize a creation config dict for idempotency comparison.
        Returns a canonical JSON string."""
        c = copy.deepcopy(config)
        # Ensure default_cache_behavior always has path_pattern="*"
        if "default_cache_behavior" in c and c["default_cache_behavior"] is not None:
            c["default_cache_behavior"]["path_pattern"] = "*"
        # Canonicalize nested structures
        if "origins" in c and c["origins"]:
            c["origins"] = sorted(c["origins"], key=lambda x: x.get("origin_id", ""))
        if "cache_behaviors" in c and c["cache_behaviors"]:
            c["cache_behaviors"] = sorted(c["cache_behaviors"], key=lambda x: x.get("path_pattern", ""))
        if "origin_groups" in c and c["origin_groups"]:
            c["origin_groups"] = sorted(c["origin_groups"], key=lambda x: x.get("origin_group_name", ""))
        if "custom_error_responses" in c and c["custom_error_responses"]:
            c["custom_error_responses"] = sorted(c["custom_error_responses"], key=lambda x: x.get("error_code", 0))
        if "aliases" in c and c["aliases"]:
            c["aliases"] = sorted(c["aliases"])
        return json.dumps(c, sort_keys=True, default=str)

    def _hash_creation_config(self, config: dict) -> str:
        """Create a normalized hash of the creation configuration for idempotency comparison."""
        return self._normalize_config_for_comparison(config)

    def _extract_distribution_config(self, dist_id: str) -> dict:
        """Extract the mutable configuration of a distribution as a dict, plus the ETag."""
        self._process_pending()
        dist = self._get_distribution_or_error(dist_id)

        # Get origins for this distribution
        origins_list = []
        for key, origin in self.config.origins.items():
            if key.startswith(f"{dist_id}:"):
                o = origin.model_dump()
                o.pop("created_at", None)
                o.pop("distribution_id", None)
                origins_list.append(o)

        # Get default cache behavior
        default_cb = None
        non_default_cbs = []
        for key, cb in self.config.cache_behaviors.items():
            if key.startswith(f"{dist_id}:"):
                cb_dict = cb.model_dump()
                cb_dict.pop("cache_behavior_id", None)
                cb_dict.pop("distribution_id", None)
                cb_dict.pop("is_default", None)
                if cb.is_default:
                    default_cb = cb_dict
                else:
                    non_default_cbs.append(cb_dict)

        # Get origin groups
        origin_groups_list = []
        for key, og in self.config.origin_groups.items():
            if key.startswith(f"{dist_id}:"):
                og_dict = og.model_dump()
                og_dict.pop("origin_group_id", None)
                og_dict.pop("distribution_id", None)
                origin_groups_list.append(og_dict)

        # Get viewer certificate
        viewer_cert = None
        if dist_id in self.config.viewer_certificates:
            vc = self.config.viewer_certificates[dist_id]
            vc_dict = vc.model_dump()
            vc_dict.pop("distribution_id", None)
            viewer_cert = vc_dict

        # Get aliases
        aliases_list = []
        for key, alias in self.config.aliases.items():
            if key.startswith(f"{dist_id}:"):
                aliases_list.append(alias.cname)

        # Get geo restriction
        geo_restriction = None
        if dist_id in self.config.geo_restrictions:
            gr = self.config.geo_restrictions[dist_id]
            geo_restriction = {"restriction_type": gr.restriction_type, "locations": gr.locations}
        else:
            geo_restriction = {"restriction_type": "none", "locations": []}

        # Get custom error responses
        cer_list = []
        for key, cer in self.config.custom_error_responses.items():
            if key.startswith(f"{dist_id}:"):
                cer_dict = cer.model_dump()
                cer_dict.pop("distribution_id", None)
                cer_list.append(cer_dict)

        config = {
            "caller_reference": dist.caller_reference,
            "comment": dist.comment,
            "enabled": dist.enabled,
            "default_root_object": dist.default_root_object,
            "http_version": dist.http_version,
            "is_ipv6_enabled": dist.is_ipv6_enabled,
            "price_class": dist.price_class,
            "web_acl_id": dist.web_acl_id,
            "origins": origins_list,
            "default_cache_behavior": default_cb,
            "cache_behaviors": non_default_cbs,
            "origin_groups": origin_groups_list,
            "viewer_certificate": viewer_cert,
            "aliases": aliases_list,
            "geo_restriction": geo_restriction,
            "custom_error_responses": cer_list,
        }
        return config

    def _apply_distribution_config(self, dist_id: str, config_dict: dict) -> None:
        """Apply a configuration dict to an existing distribution."""
        dist = self._get_distribution_or_error(dist_id)

        # Update simple fields
        for field in ["comment", "default_root_object", "http_version", "is_ipv6_enabled",
                       "price_class", "web_acl_id", "enabled"]:
            if field in config_dict:
                setattr(dist, field, config_dict[field])

        # Handle origins - replace all origins for this distribution
        keys_to_delete = [k for k in self.config.origins if k.startswith(f"{dist_id}:")]
        for k in keys_to_delete:
            del self.config.origins[k]

        if "origins" in config_dict and config_dict["origins"]:
            for orig_dict in config_dict["origins"]:
                self._validate_origin_dict(orig_dict)
                oid = orig_dict["origin_id"]
                key = self._origin_key(dist_id, oid)
                origin = Origin(
                    origin_id=oid,
                    distribution_id=dist_id,
                    domain_name=orig_dict.get("domain_name", ""),
                    origin_path=orig_dict.get("origin_path", ""),
                    connection_attempts=orig_dict.get("connection_attempts", 3),
                    connection_timeout=orig_dict.get("connection_timeout", 10),
                    read_timeout=orig_dict.get("read_timeout", 60),
                    origin_shield_enabled=orig_dict.get("origin_shield_enabled", False),
                    origin_shield_region=orig_dict.get("origin_shield_region"),
                    custom_origin_config=orig_dict.get("custom_origin_config"),
                    s3_origin_config=orig_dict.get("s3_origin_config"),
                    created_at=self._now()
                )
                self.config.origins[key] = origin

        # Get valid origin IDs after creating origins
        valid_origin_ids = self._get_origin_ids(dist_id)

        # Handle cache behaviors - replace all
        keys_to_delete = [k for k in self.config.cache_behaviors if k.startswith(f"{dist_id}:")]
        for k in keys_to_delete:
            del self.config.cache_behaviors[k]

        # Default cache behavior
        if "default_cache_behavior" in config_dict and config_dict["default_cache_behavior"]:
            dcbd = config_dict["default_cache_behavior"]
            dcbd["path_pattern"] = "*"  # Force immutability
            self._validate_cache_behavior_dict(dcbd, valid_origin_ids)
            cb_id = self._generate_cache_behavior_id()
            cb = CacheBehavior(
                cache_behavior_id=cb_id,
                distribution_id=dist_id,
                path_pattern="*",
                target_origin_id=dcbd.get("target_origin_id", ""),
                viewer_protocol_policy=dcbd.get("viewer_protocol_policy", "redirect-to-https"),
                allowed_methods=dcbd.get("allowed_methods", ["GET", "HEAD"]),
                cached_methods=dcbd.get("cached_methods", ["GET", "HEAD"]),
                compress=dcbd.get("compress", False),
                default_ttl=dcbd.get("default_ttl", 86400),
                min_ttl=dcbd.get("min_ttl", 0),
                max_ttl=dcbd.get("max_ttl", 31536000),
                smooth_streaming=dcbd.get("smooth_streaming", False),
                field_level_encryption_id=dcbd.get("field_level_encryption_id", ""),
                response_headers_policy_id=dcbd.get("response_headers_policy_id", ""),
                trusted_key_groups=dcbd.get("trusted_key_groups", []),
                is_default=True
            )
            self.config.cache_behaviors[self._cb_key(dist_id, cb_id)] = cb

        # Non-default cache behaviors
        if "cache_behaviors" in config_dict and config_dict["cache_behaviors"]:
            for cbd in config_dict["cache_behaviors"]:
                self._validate_cache_behavior_dict(cbd, valid_origin_ids)
                if cbd.get("path_pattern") == "*":
                    raise ValueError("Non-default cache behavior cannot have path pattern '*'")
                cb_id = self._generate_cache_behavior_id()
                cb = CacheBehavior(
                    cache_behavior_id=cb_id,
                    distribution_id=dist_id,
                    path_pattern=cbd.get("path_pattern", ""),
                    target_origin_id=cbd.get("target_origin_id", ""),
                    viewer_protocol_policy=cbd.get("viewer_protocol_policy", "redirect-to-https"),
                    allowed_methods=cbd.get("allowed_methods", ["GET", "HEAD"]),
                    cached_methods=cbd.get("cached_methods", ["GET", "HEAD"]),
                    compress=cbd.get("compress", False),
                    default_ttl=cbd.get("default_ttl", 86400),
                    min_ttl=cbd.get("min_ttl", 0),
                    max_ttl=cbd.get("max_ttl", 31536000),
                    smooth_streaming=cbd.get("smooth_streaming", False),
                    field_level_encryption_id=cbd.get("field_level_encryption_id", ""),
                    response_headers_policy_id=cbd.get("response_headers_policy_id", ""),
                    trusted_key_groups=cbd.get("trusted_key_groups", []),
                    is_default=False
                )
                self.config.cache_behaviors[self._cb_key(dist_id, cb_id)] = cb

        # Check total cache behavior count
        total_cbs = sum(1 for k in self.config.cache_behaviors if k.startswith(f"{dist_id}:"))
        if total_cbs > CACHE_BEHAVIOR_QUOTA:
            raise ValueError(f"Exceeded maximum of {CACHE_BEHAVIOR_QUOTA} cache behaviors per distribution")

        # Handle origin groups
        keys_to_delete = [k for k in self.config.origin_groups if k.startswith(f"{dist_id}:")]
        for k in keys_to_delete:
            del self.config.origin_groups[k]

        if "origin_groups" in config_dict and config_dict["origin_groups"]:
            for ogd in config_dict["origin_groups"]:
                prim = ogd.get("primary_origin_id")
                sec = ogd.get("secondary_origin_id")
                if prim == sec:
                    raise ValueError("Primary and secondary origin IDs must differ")
                if prim not in valid_origin_ids:
                    raise ValueError(f"Primary origin '{prim}' does not exist")
                if sec not in valid_origin_ids:
                    raise ValueError(f"Secondary origin '{sec}' does not exist")
                og_id = self._generate_origin_group_id()
                og = OriginGroup(
                    origin_group_id=og_id,
                    distribution_id=dist_id,
                    origin_group_name=ogd.get("origin_group_name", ""),
                    primary_origin_id=prim,
                    secondary_origin_id=sec,
                    failover_status_codes=ogd.get("failover_status_codes", [500, 502, 503, 504]),
                    selection_criteria=ogd.get("selection_criteria", "default")
                )
                self.config.origin_groups[self._og_key(dist_id, og_id)] = og

        # Check origin group count
        total_ogs = sum(1 for k in self.config.origin_groups if k.startswith(f"{dist_id}:"))
        if total_ogs > ORIGIN_GROUP_QUOTA:
            raise ValueError(f"Exceeded maximum of {ORIGIN_GROUP_QUOTA} origin groups per distribution")

        # Handle viewer certificate
        if dist_id in self.config.viewer_certificates:
            del self.config.viewer_certificates[dist_id]

        if "viewer_certificate" in config_dict and config_dict["viewer_certificate"]:
            vcd = config_dict["viewer_certificate"]
            # Validate ACM certificate region
            self._validate_acm_certificate(
                vcd.get("certificate_source", "cloudfront"),
                vcd.get("acm_certificate_arn")
            )
            vc = ViewerCertificate(
                distribution_id=dist_id,
                certificate_source=vcd.get("certificate_source", "cloudfront"),
                acm_certificate_arn=vcd.get("acm_certificate_arn"),
                iam_certificate_id=vcd.get("iam_certificate_id"),
                cloudfront_default_certificate=vcd.get("cloudfront_default_certificate", False),
                ssl_support_method=vcd.get("ssl_support_method", "sni-only"),
                minimum_protocol_version=vcd.get("minimum_protocol_version", "TLSv1.2_2021"),
                certificate=vcd.get("certificate", "")
            )
            self.config.viewer_certificates[dist_id] = vc

        # Handle aliases
        keys_to_delete = [k for k in self.config.aliases if k.startswith(f"{dist_id}:")]
        for k in keys_to_delete:
            old_cname = k.split(":", 1)[1]
            if old_cname in self.config.used_cnames:
                del self.config.used_cnames[old_cname]
            del self.config.aliases[k]

        if "aliases" in config_dict and config_dict["aliases"]:
            for cname in config_dict["aliases"]:
                if cname in self.config.used_cnames and self.config.used_cnames[cname] != dist_id:
                    raise ValueError(f"CNAME '{cname}' is already associated with another distribution")
                self.config.used_cnames[cname] = dist_id
                alias = Alias(distribution_id=dist_id, cname=cname)
                self.config.aliases[self._alias_key(dist_id, cname)] = alias

        # Check alias count
        total_aliases = sum(1 for k in self.config.aliases if k.startswith(f"{dist_id}:"))
        if total_aliases > ALIAS_QUOTA:
            raise ValueError(f"Exceeded maximum of {ALIAS_QUOTA} aliases per distribution")

        # Handle geo restriction
        if dist_id in self.config.geo_restrictions:
            del self.config.geo_restrictions[dist_id]

        gr_dict = config_dict.get("geo_restriction", {"restriction_type": "none", "locations": []})
        gr = GeoRestriction(
            distribution_id=dist_id,
            restriction_type=gr_dict.get("restriction_type", "none"),
            locations=gr_dict.get("locations", [])
        )
        self.config.geo_restrictions[dist_id] = gr

        # Handle custom error responses
        keys_to_delete = [k for k in self.config.custom_error_responses if k.startswith(f"{dist_id}:")]
        for k in keys_to_delete:
            del self.config.custom_error_responses[k]

        if "custom_error_responses" in config_dict and config_dict["custom_error_responses"]:
            for cerd in config_dict["custom_error_responses"]:
                error_code = cerd.get("error_code")
                if error_code is None:
                    raise ValueError("Each custom_error_response must have an 'error_code'")
                rpp = cerd.get("response_page_path")
                rc = cerd.get("response_code")
                if rpp is not None and rc is None:
                    raise ValueError("response_code is required when response_page_path is set")
                if rc is not None and rpp is None:
                    raise ValueError("response_page_path is required when response_code is set")
                # Validate that the response page path is covered by a cache behavior
                self._validate_error_response_path_covered(dist_id, rpp)
                cer = CustomErrorResponse(
                    error_code=error_code,
                    distribution_id=dist_id,
                    response_page_path=rpp,
                    response_code=rc,
                    error_caching_min_ttl=cerd.get("error_caching_min_ttl", 300)
                )
                self.config.custom_error_responses[self._cer_key(dist_id, error_code)] = cer

        # Update the distribution metadata
        dist.last_modified_time = self._now()
        dist.status = "InProgress"
        dist.etag = self._generate_etag()
        self.config.pending_deployments[dist_id] = 3  # Takes 3 ticks to deploy

    def _get_distribution_response(self, dist: Distribution) -> dict:
        """Create a clean response dict for a distribution."""
        return dist.model_dump()

    # ============================================================
    # Agent Tools
    # ============================================================

    @tool
    def create_distribution(
        self,
        caller_reference: Optional[str] = None,
        comment: str = "",
        enabled: bool = True,
        default_root_object: str = "",
        http_version: str = "http2",
        is_ipv6_enabled: bool = True,
        price_class: str = "PriceClass_All",
        web_acl_id: Optional[str] = None,
        origins: Optional[list] = None,
        default_cache_behavior: Optional[dict] = None,
        cache_behaviors: Optional[list] = None,
        origin_groups: Optional[list] = None,
        viewer_certificate: Optional[dict] = None,
        aliases: Optional[list] = None,
        geo_restriction: Optional[dict] = None,
        custom_error_responses: Optional[list] = None
    ) -> dict:
        """Creates a new CloudFront distribution.

        Args:
            caller_reference: Unique idempotency token (1-128 chars).
            comment: Description (max 128 chars).
            enabled: Whether the distribution is initially enabled.
            default_root_object: Default object for root URL.
            http_version: HTTP versions supported.
            is_ipv6_enabled: IPv6 support.
            price_class: Price class for edge locations.
            web_acl_id: WAF web ACL ID to associate.
            origins: List of origin configuration dicts.
            default_cache_behavior: Default cache behavior configuration.
            cache_behaviors: Optional list of additional non-default cache behavior dicts.
            origin_groups: Optional list of origin group dicts.
            viewer_certificate: SSL/TLS certificate configuration.
            aliases: List of alternate domain name strings.
            geo_restriction: Geo restriction dict.
            custom_error_responses: List of custom error response dicts.

        Returns:
            Dictionary with the created Distribution object including its ETag.
        """
        self._process_pending()

        if not caller_reference or len(caller_reference) < 1 or len(caller_reference) > 128:
            raise ValueError("caller_reference must be 1-128 characters")
        if len(comment) > 128:
            raise ValueError("Comment must be at most 128 characters")
        if http_version not in VALID_HTTP_VERSIONS:
            raise ValueError(f"Invalid http_version: {http_version}")
        if price_class not in VALID_PRICE_CLASSES:
            raise ValueError(f"Invalid price_class: {price_class}")
        if default_root_object.startswith("/"):
            raise ValueError("default_root_object must not start with '/'")

        if len(self.config.distributions) >= DISTRIBUTION_QUOTA:
            raise ValueError(f"Cannot create more than {DISTRIBUTION_QUOTA} distributions")

        origins = origins or []
        if len(origins) == 0:
            raise ValueError("At least one origin is required")
        if len(origins) > ORIGIN_QUOTA:
            raise ValueError(f"Maximum {ORIGIN_QUOTA} origins per distribution")

        for orig_dict in origins:
            self._validate_origin_dict(orig_dict)

        valid_origin_ids = set()
        for o in origins:
            valid_origin_ids.add(o["origin_id"])

        if not default_cache_behavior:
            raise ValueError("default_cache_behavior is required")

        import copy as _copy
        default_cache_behavior = _copy.deepcopy(default_cache_behavior)
        cache_behaviors = _copy.deepcopy(cache_behaviors) if cache_behaviors else []

        default_cache_behavior["path_pattern"] = "*"

        target_oid = default_cache_behavior.get("target_origin_id", "")
        if target_oid not in valid_origin_ids:
            raise ValueError(f"default_cache_behavior target_origin_id '{target_oid}' not found in origins")

        self._validate_cache_behavior_dict(default_cache_behavior, valid_origin_ids)

        creation_config = {
            "comment": comment,
            "enabled": enabled,
            "default_root_object": default_root_object,
            "http_version": http_version,
            "is_ipv6_enabled": is_ipv6_enabled,
            "price_class": price_class,
            "web_acl_id": web_acl_id,
            "origins": origins,
            "default_cache_behavior": default_cache_behavior,
            "cache_behaviors": cache_behaviors,
            "origin_groups": origin_groups or [],
            "viewer_certificate": viewer_certificate,
            "aliases": aliases or [],
            "geo_restriction": geo_restriction or {"restriction_type": "none", "locations": []},
            "custom_error_responses": custom_error_responses or [],
        }
        current_hash = self._hash_creation_config(creation_config)

        if caller_reference in self.config.used_caller_references:
            existing_dist_id = self.config.used_caller_references[caller_reference]
            if existing_dist_id in self.config.distributions:
                if caller_reference in self.config.caller_reference_configs:
                    stored_hash = self.config.caller_reference_configs[caller_reference]
                    if current_hash == stored_hash:
                        dist = self.config.distributions[existing_dist_id]
                        return {"distribution": self._get_distribution_response(dist), "etag": dist.etag}
                    else:
                        raise ValueError(
                            f"CallerReferenceAlreadyExists: caller_reference '{caller_reference}' "
                            f"is already used with a different configuration"
                        )
                dist = self.config.distributions[existing_dist_id]
                return {"distribution": self._get_distribution_response(dist), "etag": dist.etag}

        aliases_list = aliases or []
        if len(aliases_list) > ALIAS_QUOTA:
            raise ValueError(f"Maximum {ALIAS_QUOTA} aliases per distribution")

        for cname in aliases_list:
            if cname in self.config.used_cnames:
                raise ValueError(f"CNAME '{cname}' is already associated with another distribution")

        if aliases_list and not viewer_certificate:
            raise ValueError("A viewer certificate is required when aliases are specified")

        if viewer_certificate:
            cert_source = viewer_certificate.get("certificate_source", "cloudfront")
            if cert_source == "acm":
                if not viewer_certificate.get("acm_certificate_arn"):
                    raise ValueError("acm_certificate_arn is required when certificate_source is 'acm'")
                self._validate_acm_certificate(cert_source, viewer_certificate.get("acm_certificate_arn"))
            elif cert_source == "iam":
                if not viewer_certificate.get("iam_certificate_id"):
                    raise ValueError("iam_certificate_id is required when certificate_source is 'iam'")
            if cert_source == "cloudfront" and aliases_list:
                if viewer_certificate.get("cloudfront_default_certificate", False):
                    raise ValueError("CloudFront default certificate cannot be used with aliases")

        origin_groups_list = origin_groups or []
        if len(origin_groups_list) > ORIGIN_GROUP_QUOTA:
            raise ValueError(f"Maximum {ORIGIN_GROUP_QUOTA} origin groups per distribution")

        for og_dict in origin_groups_list:
            prim = og_dict.get("primary_origin_id")
            sec = og_dict.get("secondary_origin_id")
            if prim == sec:
                raise ValueError("Primary and secondary origin IDs must differ")
            if prim not in valid_origin_ids:
                raise ValueError(f"Primary origin '{prim}' does not exist")
            if sec not in valid_origin_ids:
                raise ValueError(f"Secondary origin '{sec}' does not exist")

        cer_list = custom_error_responses or []
        for cerd in cer_list:
            error_code = cerd.get("error_code")
            if error_code is None:
                raise ValueError("Each custom_error_response must have an 'error_code'")
            if error_code not in VALID_ERROR_CODES:
                raise ValueError(f"Invalid error_code: {error_code}")
            rpp = cerd.get("response_page_path")
            rc = cerd.get("response_code")
            if rpp is not None and not rpp.startswith("/"):
                raise ValueError("response_page_path must start with '/'")
            if rpp is not None and rc is None:
                raise ValueError("response_code is required when response_page_path is set")
            if rc is not None and rc not in VALID_RESPONSE_CODES:
                raise ValueError(f"Invalid response_code: {rc}")
            if rc is not None and rpp is None:
                raise ValueError("response_page_path is required when response_code is set")

        gr_dict = geo_restriction or {"restriction_type": "none", "locations": []}
        if gr_dict.get("restriction_type") not in VALID_GEO_TYPES:
            raise ValueError(f"Invalid restriction_type: {gr_dict.get('restriction_type')}")
        if gr_dict.get("restriction_type") != "none":
            locations = gr_dict.get("locations", [])
            for loc in locations:
                if not re.match(r"^[A-Z]{2}$", loc):
                    raise ValueError(f"Invalid location code: {loc}")

        all_cbs = [default_cache_behavior] + cache_behaviors
        if len(all_cbs) > CACHE_BEHAVIOR_QUOTA:
            raise ValueError(f"Maximum {CACHE_BEHAVIOR_QUOTA} cache behaviors per distribution")

        path_patterns = set()
        for cb_dict in all_cbs:
            pp = cb_dict.get("path_pattern", "")
            if pp in path_patterns:
                raise ValueError(f"Duplicate path pattern: {pp}")
            path_patterns.add(pp)
            target = cb_dict.get("target_origin_id", "")
            if target not in valid_origin_ids:
                raise ValueError(f"target_origin_id '{target}' not found in origins")
            self._validate_cache_behavior_dict(cb_dict, valid_origin_ids)

        for cb_dict in cache_behaviors:
            if cb_dict.get("path_pattern") == "*":
                raise ValueError("Non-default cache behavior cannot have path pattern '*'")

        dist_id = self._generate_distribution_id()
        now = self._now()
        etag = self._generate_etag()

        dist = Distribution(
            distribution_id=dist_id,
            arn=self._generate_arn(dist_id),
            caller_reference=caller_reference,
            domain_name=self._generate_domain_name(),
            status="InProgress",
            enabled=enabled,
            comment=comment,
            default_root_object=default_root_object,
            http_version=http_version,
            is_ipv6_enabled=is_ipv6_enabled,
            price_class=price_class,
            web_acl_id=web_acl_id,
            etag=etag,
            in_progress_invalidation_batches=0,
            last_modified_time=now,
            created_at=now
        )

        self.config.distributions[dist_id] = dist
        self.config.used_caller_references[caller_reference] = dist_id
        self.config.caller_reference_configs[caller_reference] = current_hash
        self.config.pending_deployments[dist_id] = 3

        for orig_dict in origins:
            oid = orig_dict["origin_id"]
            key = self._origin_key(dist_id, oid)
            origin = Origin(
                origin_id=oid,
                distribution_id=dist_id,
                domain_name=orig_dict.get("domain_name", ""),
                origin_path=orig_dict.get("origin_path", ""),
                connection_attempts=orig_dict.get("connection_attempts", 3),
                connection_timeout=orig_dict.get("connection_timeout", 10),
                read_timeout=orig_dict.get("read_timeout", 60),
                origin_shield_enabled=orig_dict.get("origin_shield_enabled", False),
                origin_shield_region=orig_dict.get("origin_shield_region"),
                custom_origin_config=orig_dict.get("custom_origin_config"),
                s3_origin_config=orig_dict.get("s3_origin_config"),
                created_at=now
            )
            self.config.origins[key] = origin

        dcbd = default_cache_behavior
        cb_id = self._generate_cache_behavior_id()
        cb = CacheBehavior(
            cache_behavior_id=cb_id,
            distribution_id=dist_id,
            path_pattern="*",
            target_origin_id=dcbd.get("target_origin_id", ""),
            viewer_protocol_policy=dcbd.get("viewer_protocol_policy", "redirect-to-https"),
            allowed_methods=dcbd.get("allowed_methods", ["GET", "HEAD"]),
            cached_methods=dcbd.get("cached_methods", ["GET", "HEAD"]),
            compress=dcbd.get("compress", False),
            default_ttl=dcbd.get("default_ttl", 86400),
            min_ttl=dcbd.get("min_ttl", 0),
            max_ttl=dcbd.get("max_ttl", 31536000),
            smooth_streaming=dcbd.get("smooth_streaming", False),
            field_level_encryption_id=dcbd.get("field_level_encryption_id", ""),
            response_headers_policy_id=dcbd.get("response_headers_policy_id", ""),
            trusted_key_groups=dcbd.get("trusted_key_groups", []),
            is_default=True
        )
        self.config.cache_behaviors[self._cb_key(dist_id, cb_id)] = cb

        for cbd in cache_behaviors:
            cb_id = self._generate_cache_behavior_id()
            cb = CacheBehavior(
                cache_behavior_id=cb_id,
                distribution_id=dist_id,
                path_pattern=cbd.get("path_pattern", ""),
                target_origin_id=cbd.get("target_origin_id", ""),
                viewer_protocol_policy=cbd.get("viewer_protocol_policy", "redirect-to-https"),
                allowed_methods=cbd.get("allowed_methods", ["GET", "HEAD"]),
                cached_methods=cbd.get("cached_methods", ["GET", "HEAD"]),
                compress=cbd.get("compress", False),
                default_ttl=cbd.get("default_ttl", 86400),
                min_ttl=cbd.get("min_ttl", 0),
                max_ttl=cbd.get("max_ttl", 31536000),
                smooth_streaming=cbd.get("smooth_streaming", False),
                field_level_encryption_id=cbd.get("field_level_encryption_id", ""),
                response_headers_policy_id=cbd.get("response_headers_policy_id", ""),
                trusted_key_groups=cbd.get("trusted_key_groups", []),
                is_default=False
            )
            self.config.cache_behaviors[self._cb_key(dist_id, cb_id)] = cb

        if origin_groups:
            for og_dict in origin_groups:
                og_id = self._generate_origin_group_id()
                og = OriginGroup(
                    origin_group_id=og_id,
                    distribution_id=dist_id,
                    origin_group_name=og_dict.get("origin_group_name", ""),
                    primary_origin_id=og_dict.get("primary_origin_id", ""),
                    secondary_origin_id=og_dict.get("secondary_origin_id", ""),
                    failover_status_codes=og_dict.get("failover_status_codes", [500, 502, 503, 504]),
                    selection_criteria=og_dict.get("selection_criteria", "default")
                )
                self.config.origin_groups[self._og_key(dist_id, og_id)] = og

        if viewer_certificate:
            vc = ViewerCertificate(
                distribution_id=dist_id,
                certificate_source=viewer_certificate.get("certificate_source", "cloudfront"),
                acm_certificate_arn=viewer_certificate.get("acm_certificate_arn"),
                iam_certificate_id=viewer_certificate.get("iam_certificate_id"),
                cloudfront_default_certificate=viewer_certificate.get("cloudfront_default_certificate", False),
                ssl_support_method=viewer_certificate.get("ssl_support_method", "sni-only"),
                minimum_protocol_version=viewer_certificate.get("minimum_protocol_version", "TLSv1.2_2021"),
                certificate=viewer_certificate.get("certificate", "")
            )
            self.config.viewer_certificates[dist_id] = vc
        else:
            vc = ViewerCertificate(
                distribution_id=dist_id,
                certificate_source="cloudfront",
                cloudfront_default_certificate=True,
                ssl_support_method="sni-only",
                minimum_protocol_version="TLSv1.2_2021"
            )
            self.config.viewer_certificates[dist_id] = vc

        if aliases_list:
            for cname in aliases_list:
                self.config.used_cnames[cname] = dist_id
                alias = Alias(distribution_id=dist_id, cname=cname)
                self.config.aliases[self._alias_key(dist_id, cname)] = alias

        gr = GeoRestriction(
            distribution_id=dist_id,
            restriction_type=gr_dict.get("restriction_type", "none"),
            locations=gr_dict.get("locations", [])
        )
        self.config.geo_restrictions[dist_id] = gr

        if cer_list:
            for cerd in cer_list:
                rpp = cerd.get("response_page_path")
                if rpp is not None:
                    covered = any(self._path_matches_pattern(rpp, pp) for pp in path_patterns)
                    if not covered:
                        raise ValueError(
                            f"Custom error response page path '{rpp}' is not covered by any cache behavior's path pattern"
                        )
                cer = CustomErrorResponse(
                    error_code=cerd.get("error_code"),
                    distribution_id=dist_id,
                    response_page_path=rpp,
                    response_code=cerd.get("response_code"),
                    error_caching_min_ttl=cerd.get("error_caching_min_ttl", 300)
                )
                self.config.custom_error_responses[self._cer_key(dist_id, cerd["error_code"])] = cer

        return {"distribution": self._get_distribution_response(dist), "etag": dist.etag}

    @tool
    def get_distribution(self, distribution_id: str) -> dict:
        """Retrieves the full details of a distribution.

        Args:
            distribution_id: The ID of the distribution to retrieve.

        Returns:
            Dictionary with the Distribution object.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)
        return {"distribution": self._get_distribution_response(dist)}

    @tool
    def get_distribution_config(self, distribution_id: str) -> dict:
        """Retrieves the mutable configuration of a distribution, plus the ETag.

        Args:
            distribution_id: The ID of the distribution.

        Returns:
            Dictionary with DistributionConfig and ETag.
        """
        self._process_pending()
        config = self._extract_distribution_config(distribution_id)
        dist = self._get_distribution_or_error(distribution_id)
        config["etag"] = dist.etag
        return {"distribution_config": config, "etag": dist.etag}

    @tool
    def update_distribution(self, distribution_id: str, if_match: str, distribution_config: dict) -> dict:
        """Updates an existing distribution's configuration.

        Args:
            distribution_id: The ID of the distribution to update.
            if_match: The current ETag value obtained from get_distribution.
            distribution_config: The complete updated DistributionConfig dict.

        Returns:
            Dictionary with the updated Distribution object and new ETag.
        """
        self._process_pending()

        dist = self._get_distribution_or_error(distribution_id)
        if dist.etag != if_match:
            raise ValueError(f"InvalidIfMatchVersion: The If-Match version is stale. Current ETag: {dist.etag}")

        old_price_class = dist.price_class

        vc = distribution_config.get("viewer_certificate")
        if vc:
            self._validate_acm_certificate(
                vc.get("certificate_source", "cloudfront"),
                vc.get("acm_certificate_arn")
            )

        self._apply_distribution_config(distribution_id, distribution_config)

        dist = self._get_distribution_or_error(distribution_id)
        dist.etag = self._generate_etag()
        dist.last_modified_time = self._now()

        if old_price_class != dist.price_class:
            dist.status = "InProgress"
            self.config.pending_deployments[distribution_id] = 3

        return {"distribution": self._get_distribution_response(dist), "etag": dist.etag}

    @tool
    def delete_distribution(self, distribution_id: str, if_match: str) -> dict:
        """Permanently deletes a distribution.

        Args:
            distribution_id: The ID of the distribution to delete.
            if_match: The current ETag value.

        Returns:
            Dictionary with a confirmation message.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        if dist.etag != if_match:
            raise ValueError(f"InvalidIfMatchVersion: The If-Match version is stale. Current ETag: {dist.etag}")

        if dist.enabled:
            raise ValueError("DistributionNotDisabled: The distribution must be disabled before deletion")

        if dist.status != "Deployed":
            raise ValueError("DistributionNotDisabled: The distribution must be in 'Deployed' status before deletion")

        dist_id = distribution_id

        alias_keys = [k for k in self.config.aliases if k.startswith(f"{dist_id}:")]
        for k in alias_keys:
            cname = k.split(":", 1)[1]
            if cname in self.config.used_cnames:
                del self.config.used_cnames[cname]
            del self.config.aliases[k]

        origin_keys = [k for k in self.config.origins if k.startswith(f"{dist_id}:")]
        for k in origin_keys:
            del self.config.origins[k]

        cb_keys = [k for k in self.config.cache_behaviors if k.startswith(f"{dist_id}:")]
        for k in cb_keys:
            del self.config.cache_behaviors[k]

        og_keys = [k for k in self.config.origin_groups if k.startswith(f"{dist_id}:")]
        for k in og_keys:
            del self.config.origin_groups[k]

        if dist_id in self.config.viewer_certificates:
            del self.config.viewer_certificates[dist_id]

        if dist_id in self.config.geo_restrictions:
            del self.config.geo_restrictions[dist_id]

        cer_keys = [k for k in self.config.custom_error_responses if k.startswith(f"{dist_id}:")]
        for k in cer_keys:
            del self.config.custom_error_responses[k]

        inv_keys = [k for k in self.config.invalidations if k.startswith(f"{dist_id}:")]
        for k in inv_keys:
            if k in self.config.pending_invalidations:
                del self.config.pending_invalidations[k]
            del self.config.invalidations[k]

        if dist_id in self.config.pending_deployments:
            del self.config.pending_deployments[dist_id]

        caller_ref = dist.caller_reference
        if caller_ref in self.config.used_caller_references:
            del self.config.used_caller_references[caller_ref]
        if caller_ref in self.config.caller_reference_configs:
            del self.config.caller_reference_configs[caller_ref]

        del self.config.distributions[dist_id]

        return {"message": f"Successfully deleted distribution {dist_id}"}

    @tool
    def enable_distribution(self, distribution_id: str) -> dict:
        """Enables a disabled distribution.

        Args:
            distribution_id: The ID of the distribution to enable.

        Returns:
            Dictionary with the updated Distribution object.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        config = self._extract_distribution_config(distribution_id)
        config["enabled"] = True

        result = self.update_distribution(distribution_id, dist.etag, config)
        return result

    @tool
    def disable_distribution(self, distribution_id: str) -> dict:
        """Disables a distribution (prerequisite for deletion).

        Args:
            distribution_id: The ID of the distribution to disable.

        Returns:
            Dictionary with the updated Distribution object.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        config = self._extract_distribution_config(distribution_id)
        config["enabled"] = False

        result = self.update_distribution(distribution_id, dist.etag, config)
        return result

    @tool
    def list_distributions(self, max_items: int = 20, marker: Optional[str] = None) -> dict:
        """Lists all distributions with optional pagination.

        Args:
            distribution_id: The ID of the distribution.
            max_items: Maximum number of items to return (1-100).
            marker: Pagination marker from a previous list response.

        Returns:
            Dictionary with the list of distributions and pagination info.
        """
        self._process_pending()
        if max_items < 1 or max_items > 100:
            raise ValueError("max_items must be between 1 and 100")

        dist_ids = sorted(self.config.distributions.keys())

        start_idx = 0
        if marker:
            try:
                start_idx = dist_ids.index(marker) + 1
            except ValueError:
                start_idx = 0

        selected_ids = dist_ids[start_idx:start_idx + max_items]
        distributions = [self._get_distribution_response(self.config.distributions[did]) for did in selected_ids]

        result = {
            "distributions": distributions,
            "quantity": len(distributions),
            "is_truncated": (start_idx + max_items) < len(dist_ids)
        }
        if result["is_truncated"] and selected_ids:
            result["next_marker"] = selected_ids[-1]
        return result

    @tool
    def create_invalidation(self, distribution_id: str, caller_reference: str, paths: list) -> dict:
        """Creates a cache invalidation request.

        Args:
            distribution_id: The ID of the distribution to invalidate.
            caller_reference: Unique idempotency token (1-128 chars).
            paths: List of object paths to invalidate (e.g. '/images/*').

        Returns:
            Dictionary with the created Invalidation object.
        """
        # Do NOT call _process_pending() here so we can detect same-second calls.
        # Invalidation lifecycle is managed explicitly via processing later.
        dist = self._get_distribution_or_error(distribution_id)

        if not caller_reference or len(caller_reference) < 1 or len(caller_reference) > 128:
            raise ValueError("caller_reference must be 1-128 characters")

        if not paths or len(paths) == 0:
            raise ValueError("At least one path is required")
        if len(paths) > INVALIDATION_PATH_QUOTA:
            raise ValueError(f"Maximum {INVALIDATION_PATH_QUOTA} paths per invalidation")

        for p in paths:
            if not p.startswith("/"):
                raise ValueError(f"Path must start with '/': {p}")
            if len(p.encode("utf-8")) > 8192:
                raise ValueError(f"Path exceeds 8192 bytes: {p}")

        wildcards = [p for p in paths if "*" in p]
        if len(wildcards) > 1:
            raise ValueError("Only 1 wildcard path allowed per invalidation")

        current_time = self.config.current_time
        if wildcards:
            if self.config.last_wildcard_invalidation_time is not None:
                if current_time == self.config.last_wildcard_invalidation_time:
                    raise ValueError(
                        "Wildcard invalidation rate limit exceeded: "
                        "only 1 wildcard invalidation per second is allowed"
                    )
            self.config.last_wildcard_invalidation_time = current_time

        for inv_key, inv in self.config.invalidations.items():
            if inv_key.startswith(f"{distribution_id}:") and inv.caller_reference == caller_reference:
                if set(inv.paths) == set(paths):
                    return {"invalidation": inv.model_dump()}
                else:
                    raise ValueError("InvalidationBatchAlreadyExists: Caller reference already used with different paths")

        inv_id = self._generate_invalidation_id()
        now = self._now()
        inv = Invalidation(
            invalidation_id=inv_id,
            distribution_id=distribution_id,
            caller_reference=caller_reference,
            paths=paths,
            status="InProgress",
            create_time=now
        )
        inv_key = self._inv_key(distribution_id, inv_id)
        self.config.invalidations[inv_key] = inv
        self.config.pending_invalidations[inv_key] = 2

        dist.in_progress_invalidation_batches += 1

        return {"invalidation": inv.model_dump()}

    @tool
    def get_invalidation(self, distribution_id: str, invalidation_id: str) -> dict:
        """Retrieves the details of a specific invalidation.

        Args:
            distribution_id: The ID of the parent distribution.
            invalidation_id: The ID of the invalidation.

        Returns:
            Dictionary with the Invalidation object.
        """
        self._process_pending()
        inv_key = self._inv_key(distribution_id, invalidation_id)
        if inv_key not in self.config.invalidations:
            raise ValueError(f"Invalidation '{invalidation_id}' not found in distribution '{distribution_id}'")
        inv = self.config.invalidations[inv_key]
        return {"invalidation": inv.model_dump()}

    @tool
    def list_invalidations(self, distribution_id: str, max_items: int = 20, marker: Optional[str] = None) -> dict:
        """Lists all invalidation requests for a distribution.

        Args:
            distribution_id: The ID of the parent distribution.
            max_items: Maximum items to return (1-100).
            marker: Pagination marker.

        Returns:
            Dictionary with the list of invalidations and pagination info.
        """
        self._process_pending()
        if max_items < 1 or max_items > 100:
            raise ValueError("max_items must be between 1 and 100")

        inv_ids = sorted([
            k.split(":", 1)[1] for k in self.config.invalidations
            if k.startswith(f"{distribution_id}:")
        ])

        start_idx = 0
        if marker:
            try:
                start_idx = inv_ids.index(marker) + 1
            except ValueError:
                start_idx = 0

        selected_ids = inv_ids[start_idx:start_idx + max_items]
        invalidations = []
        for inv_id in selected_ids:
            inv_key = self._inv_key(distribution_id, inv_id)
            invalidations.append(self.config.invalidations[inv_key].model_dump())

        result = {
            "invalidations": invalidations,
            "quantity": len(invalidations),
            "is_truncated": (start_idx + max_items) < len(inv_ids)
        }
        if result["is_truncated"] and selected_ids:
            result["next_marker"] = selected_ids[-1]
        return result

    @tool
    def add_origin(
        self,
        distribution_id: str,
        domain_name: str,
        origin_id: str,
        origin_path: str = "",
        connection_attempts: int = 3,
        connection_timeout: int = 10,
        read_timeout: int = 60,
        origin_shield_enabled: bool = False,
        origin_shield_region: Optional[str] = None,
        custom_origin_config: Optional[dict] = None,
        s3_origin_config: Optional[dict] = None
    ) -> dict:
        """Adds a new origin to an existing distribution.

        Args:
            distribution_id: Parent distribution ID.
            domain_name: Origin server domain name.
            origin_id: Unique ID for this origin within the distribution.
            origin_path: Optional path prefix.
            connection_attempts: Connection attempts (1-3).
            connection_timeout: Connection timeout in seconds (1-10).
            read_timeout: Read timeout in seconds (1-120).
            origin_shield_enabled: Enable Origin Shield.
            origin_shield_region: AWS region for Origin Shield.
            custom_origin_config: Custom HTTP/S origin configuration.
            s3_origin_config: S3 origin configuration.

        Returns:
            Dictionary with confirmation of origin addition.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        origin_count = sum(1 for k in self.config.origins if k.startswith(f"{distribution_id}:"))
        if origin_count >= ORIGIN_QUOTA:
            raise ValueError(f"Maximum {ORIGIN_QUOTA} origins per distribution reached")

        if custom_origin_config and s3_origin_config:
            raise ValueError("custom_origin_config and s3_origin_config are mutually exclusive")

        if origin_shield_enabled and not origin_shield_region:
            raise ValueError("origin_shield_region is required when origin_shield_enabled is True")

        if origin_path and not origin_path.startswith("/"):
            raise ValueError("origin_path must start with '/'")

        if not (1 <= connection_attempts <= 3):
            raise ValueError("connection_attempts must be between 1 and 3")
        if not (1 <= connection_timeout <= 10):
            raise ValueError("connection_timeout must be between 1 and 10")
        if not (1 <= read_timeout <= 120):
            raise ValueError("read_timeout must be between 1 and 120")

        if self._origin_exists(distribution_id, origin_id):
            raise ValueError(f"Origin '{origin_id}' already exists in distribution '{distribution_id}'")

        config = self._extract_distribution_config(distribution_id)
        origins_list = config.get("origins", [])
        new_origin = {
            "origin_id": origin_id,
            "domain_name": domain_name,
            "origin_path": origin_path,
            "connection_attempts": connection_attempts,
            "connection_timeout": connection_timeout,
            "read_timeout": read_timeout,
            "origin_shield_enabled": origin_shield_enabled,
            "origin_shield_region": origin_shield_region,
            "custom_origin_config": custom_origin_config,
            "s3_origin_config": s3_origin_config
        }
        origins_list.append(new_origin)
        config["origins"] = origins_list

        result = self.update_distribution(distribution_id, dist.etag, config)
        return {"message": f"Origin '{origin_id}' added successfully", "distribution": result["distribution"]}

    @tool
    def update_origin(
        self,
        distribution_id: str,
        origin_id: str,
        domain_name: Optional[str] = None,
        origin_path: Optional[str] = None,
        connection_attempts: Optional[int] = None,
        connection_timeout: Optional[int] = None,
        read_timeout: Optional[int] = None,
        origin_shield_enabled: Optional[bool] = None,
        origin_shield_region: Optional[str] = None,
        custom_origin_config: Optional[dict] = None,
        s3_origin_config: Optional[dict] = None
    ) -> dict:
        """Updates an existing origin's configuration.

        Args:
            distribution_id: Parent distribution ID.
            origin_id: The ID of the origin to update.
            domain_name: Updated origin server domain name.
            origin_path: Updated path.
            connection_attempts: Updated connection attempts.
            connection_timeout: Updated timeout.
            read_timeout: Updated read timeout.
            origin_shield_enabled: Updated shield status.
            origin_shield_region: Updated shield region.
            custom_origin_config: Updated custom origin config.
            s3_origin_config: Updated S3 origin config.

        Returns:
            Dictionary with confirmation.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        origin_key = self._origin_key(distribution_id, origin_id)
        if origin_key not in self.config.origins:
            raise ValueError(f"Origin '{origin_id}' not found in distribution '{distribution_id}'")

        config = self._extract_distribution_config(distribution_id)
        origins_list = config.get("origins", [])

        found = False
        for i, orig in enumerate(origins_list):
            if orig.get("origin_id") == origin_id:
                if domain_name is not None:
                    origins_list[i]["domain_name"] = domain_name
                if origin_path is not None:
                    origins_list[i]["origin_path"] = origin_path
                if connection_attempts is not None:
                    origins_list[i]["connection_attempts"] = connection_attempts
                if connection_timeout is not None:
                    origins_list[i]["connection_timeout"] = connection_timeout
                if read_timeout is not None:
                    origins_list[i]["read_timeout"] = read_timeout
                if origin_shield_enabled is not None:
                    origins_list[i]["origin_shield_enabled"] = origin_shield_enabled
                if origin_shield_region is not None:
                    origins_list[i]["origin_shield_region"] = origin_shield_region
                if custom_origin_config is not None:
                    origins_list[i]["custom_origin_config"] = custom_origin_config
                if s3_origin_config is not None:
                    origins_list[i]["s3_origin_config"] = s3_origin_config
                found = True
                break

        if not found:
            raise ValueError(f"Origin '{origin_id}' not found")

        config["origins"] = origins_list

        for orig_dict in origins_list:
            self._validate_origin_dict(orig_dict)

        result = self.update_distribution(distribution_id, dist.etag, config)
        return {"message": f"Origin '{origin_id}' updated successfully", "distribution": result["distribution"]}

    @tool
    def remove_origin(self, distribution_id: str, origin_id: str) -> dict:
        """Removes an origin from a distribution.

        Args:
            distribution_id: Parent distribution ID.
            origin_id: The ID of the origin to remove.

        Returns:
            Dictionary with confirmation.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        origin_key = self._origin_key(distribution_id, origin_id)
        if origin_key not in self.config.origins:
            raise ValueError(f"Origin '{origin_id}' not found in distribution '{distribution_id}'")

        for cb_key, cb in self.config.cache_behaviors.items():
            if cb_key.startswith(f"{distribution_id}:") and cb.target_origin_id == origin_id:
                raise ValueError(f"Cannot remove origin '{origin_id}': it is referenced by cache behavior with path pattern '{cb.path_pattern}'")

        for og_key, og in self.config.origin_groups.items():
            if og_key.startswith(f"{distribution_id}:"):
                if og.primary_origin_id == origin_id or og.secondary_origin_id == origin_id:
                    raise ValueError(f"Cannot remove origin '{origin_id}': it is referenced by origin group '{og.origin_group_name}'")

        config = self._extract_distribution_config(distribution_id)
        origins_list = config.get("origins", [])
        config["origins"] = [o for o in origins_list if o.get("origin_id") != origin_id]

        result = self.update_distribution(distribution_id, dist.etag, config)
        return {"message": f"Origin '{origin_id}' removed successfully", "distribution": result["distribution"]}

    @tool
    def add_cache_behavior(
        self,
        distribution_id: str,
        path_pattern: str,
        target_origin_id: str,
        viewer_protocol_policy: str = "redirect-to-https",
        allowed_methods: Optional[list] = None,
        cached_methods: Optional[list] = None,
        compress: bool = False,
        default_ttl: int = 86400,
        min_ttl: int = 0,
        max_ttl: int = 31536000,
        trusted_key_groups: Optional[list] = None
    ) -> dict:
        """Adds a non-default cache behavior to a distribution.

        Args:
            distribution_id: Parent distribution ID.
            path_pattern: URL path pattern, e.g. '/api/*'.
            target_origin_id: Origin ID to route matching requests to.
            viewer_protocol_policy: Viewer protocol policy.
            allowed_methods: HTTP methods to forward.
            cached_methods: Methods eligible for caching.
            compress: Enable compression.
            default_ttl: Default TTL in seconds.
            min_ttl: Minimum TTL in seconds.
            max_ttl: Maximum TTL in seconds.
            trusted_key_groups: Key group IDs for signed URL verification.

        Returns:
            Dictionary with confirmation.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        if path_pattern == "*":
            raise ValueError("Cannot add non-default cache behavior with path pattern '*'")

        if not self._origin_exists(distribution_id, target_origin_id):
            raise ValueError(f"target_origin_id '{target_origin_id}' does not exist in distribution")

        if not (min_ttl <= default_ttl <= max_ttl):
            raise ValueError("min_ttl <= default_ttl <= max_ttl must hold")

        allowed = allowed_methods or ["GET", "HEAD"]
        cached = cached_methods or ["GET", "HEAD"]
        trusted = trusted_key_groups or []

        config = self._extract_distribution_config(distribution_id)
        existing_behaviors = config.get("cache_behaviors", [])
        if len(existing_behaviors) + 1 > (CACHE_BEHAVIOR_QUOTA - 1):
            raise ValueError(f"Exceeded maximum of {CACHE_BEHAVIOR_QUOTA} cache behaviors")

        for cb in existing_behaviors:
            if cb.get("path_pattern") == path_pattern:
                raise ValueError(f"Cache behavior with path pattern '{path_pattern}' already exists")

        new_cb = {
            "path_pattern": path_pattern,
            "target_origin_id": target_origin_id,
            "viewer_protocol_policy": viewer_protocol_policy,
            "allowed_methods": allowed,
            "cached_methods": cached,
            "compress": compress,
            "default_ttl": default_ttl,
            "min_ttl": min_ttl,
            "max_ttl": max_ttl,
            "trusted_key_groups": trusted
        }

        existing_behaviors.append(new_cb)
        config["cache_behaviors"] = existing_behaviors

        result = self.update_distribution(distribution_id, dist.etag, config)
        return {"message": f"Cache behavior for path pattern '{path_pattern}' added", "distribution": result["distribution"]}

    @tool
    def update_cache_behavior(
        self,
        distribution_id: str,
        path_pattern: str,
        target_origin_id: Optional[str] = None,
        viewer_protocol_policy: Optional[str] = None,
        allowed_methods: Optional[list] = None,
        cached_methods: Optional[list] = None,
        compress: Optional[bool] = None,
        default_ttl: Optional[int] = None,
        min_ttl: Optional[int] = None,
        max_ttl: Optional[int] = None,
        trusted_key_groups: Optional[list] = None
    ) -> dict:
        """Updates a non-default cache behavior identified by its path_pattern.

        Args:
            distribution_id: Parent distribution ID.
            path_pattern: The path pattern of the behavior to update.
            target_origin_id: Updated target origin ID.
            viewer_protocol_policy: Updated protocol policy.
            allowed_methods: Updated allowed methods.
            cached_methods: Updated cached methods.
            compress: Updated compression flag.
            default_ttl: Updated default TTL.
            min_ttl: Updated min TTL.
            max_ttl: Updated max TTL.
            trusted_key_groups: Updated trusted key groups.

        Returns:
            Dictionary with confirmation.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        if path_pattern == "*":
            raise ValueError("Cannot update the default cache behavior through this method")

        config = self._extract_distribution_config(distribution_id)
        behavior_list = config.get("cache_behaviors", [])
        found = False
        for i, cb in enumerate(behavior_list):
            if cb.get("path_pattern") == path_pattern:
                if target_origin_id is not None:
                    if not self._origin_exists(distribution_id, target_origin_id):
                        raise ValueError(f"target_origin_id '{target_origin_id}' does not exist")
                    behavior_list[i]["target_origin_id"] = target_origin_id
                if viewer_protocol_policy is not None:
                    behavior_list[i]["viewer_protocol_policy"] = viewer_protocol_policy
                if allowed_methods is not None:
                    behavior_list[i]["allowed_methods"] = allowed_methods
                if cached_methods is not None:
                    behavior_list[i]["cached_methods"] = cached_methods
                if compress is not None:
                    behavior_list[i]["compress"] = compress
                if default_ttl is not None:
                    behavior_list[i]["default_ttl"] = default_ttl
                if min_ttl is not None:
                    behavior_list[i]["min_ttl"] = min_ttl
                if max_ttl is not None:
                    behavior_list[i]["max_ttl"] = max_ttl
                if trusted_key_groups is not None:
                    behavior_list[i]["trusted_key_groups"] = trusted_key_groups
                found = True
                break

        if not found:
            raise ValueError(f"Cache behavior with path pattern '{path_pattern}' not found")

        config["cache_behaviors"] = behavior_list
        result = self.update_distribution(distribution_id, dist.etag, config)
        return {"message": f"Cache behavior for path pattern '{path_pattern}' updated", "distribution": result["distribution"]}

    @tool
    def remove_cache_behavior(self, distribution_id: str, path_pattern: str) -> dict:
        """Removes a non-default cache behavior identified by its path_pattern.

        Args:
            distribution_id: Parent distribution ID.
            path_pattern: The path pattern of the behavior to remove.

        Returns:
            Dictionary with confirmation.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        if path_pattern == "*":
            raise ValueError("Cannot remove the default cache behavior")

        config = self._extract_distribution_config(distribution_id)
        behavior_list = config.get("cache_behaviors", [])
        new_list = [cb for cb in behavior_list if cb.get("path_pattern") != path_pattern]

        if len(new_list) == len(behavior_list):
            raise ValueError(f"Cache behavior with path pattern '{path_pattern}' not found")

        config["cache_behaviors"] = new_list
        result = self.update_distribution(distribution_id, dist.etag, config)
        return {"message": f"Cache behavior for path pattern '{path_pattern}' removed", "distribution": result["distribution"]}

    @tool
    def add_origin_group(
        self,
        distribution_id: str,
        origin_group_name: str,
        primary_origin_id: str,
        secondary_origin_id: str,
        failover_status_codes: Optional[list] = None,
        selection_criteria: str = "default"
    ) -> dict:
        """Adds an origin failover group to a distribution.

        Args:
            distribution_id: Parent distribution ID.
            origin_group_name: Unique name for the group within the distribution.
            primary_origin_id: ID of the primary origin.
            secondary_origin_id: ID of the secondary origin.
            failover_status_codes: HTTP status codes that trigger failover.
            selection_criteria: Origin selection method.

        Returns:
            Dictionary with confirmation.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        og_count = sum(1 for k in self.config.origin_groups if k.startswith(f"{distribution_id}:"))
        if og_count >= ORIGIN_GROUP_QUOTA:
            raise ValueError(f"Maximum {ORIGIN_GROUP_QUOTA} origin groups per distribution reached")

        if not origin_group_name or len(origin_group_name) > 64:
            raise ValueError("origin_group_name must be 1-64 characters")

        for og_key, og in self.config.origin_groups.items():
            if og_key.startswith(f"{distribution_id}:") and og.origin_group_name == origin_group_name:
                raise ValueError(f"Origin group name '{origin_group_name}' already exists")

        if primary_origin_id == secondary_origin_id:
            raise ValueError("Primary and secondary origin IDs must differ")

        if not self._origin_exists(distribution_id, primary_origin_id):
            raise ValueError(f"Primary origin '{primary_origin_id}' does not exist")
        if not self._origin_exists(distribution_id, secondary_origin_id):
            raise ValueError(f"Secondary origin '{secondary_origin_id}' does not exist")

        fsc = failover_status_codes or [500, 502, 503, 504]
        for code in fsc:
            if code not in VALID_FAILOVER_CODES:
                raise ValueError(f"Invalid failover status code: {code}")

        if selection_criteria not in VALID_SELECTION_CRITERIA:
            raise ValueError(f"Invalid selection_criteria: {selection_criteria}")

        config = self._extract_distribution_config(distribution_id)
        og_list = config.get("origin_groups", [])
        og_list.append({
            "origin_group_name": origin_group_name,
            "primary_origin_id": primary_origin_id,
            "secondary_origin_id": secondary_origin_id,
            "failover_status_codes": fsc,
            "selection_criteria": selection_criteria
        })
        config["origin_groups"] = og_list

        result = self.update_distribution(distribution_id, dist.etag, config)
        return {"message": f"Origin group '{origin_group_name}' added", "distribution": result["distribution"]}

    @tool
    def configure_geo_restriction(self, distribution_id: str, restriction_type: str, locations: Optional[list] = None) -> dict:
        """Configures or updates the geo-restriction settings for a distribution.

        Args:
            distribution_id: Parent distribution ID.
            restriction_type: Geo restriction type: 'none', 'whitelist', or 'blacklist'.
            locations: List of country codes, e.g. ['US','CA'].

        Returns:
            Dictionary with confirmation.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        if restriction_type not in VALID_GEO_TYPES:
            raise ValueError(f"Invalid restriction_type: {restriction_type}")

        locs = locations or []
        if restriction_type != "none":
            for loc in locs:
                if not re.match(r"^[A-Z]{2}$", loc):
                    raise ValueError(f"Invalid location code: {loc}")
        else:
            locs = []

        config = self._extract_distribution_config(distribution_id)
        config["geo_restriction"] = {
            "restriction_type": restriction_type,
            "locations": locs
        }

        result = self.update_distribution(distribution_id, dist.etag, config)
        return {"message": f"Geo-restriction set to '{restriction_type}'", "distribution": result["distribution"]}

    @tool
    def configure_custom_error_response(
        self,
        distribution_id: str,
        error_code: int,
        response_page_path: Optional[str] = None,
        response_code: Optional[int] = None,
        error_caching_min_ttl: int = 300
    ) -> dict:
        """Adds or updates a custom error response for a given HTTP error code.

        Args:
            distribution_id: Parent distribution ID.
            error_code: HTTP error code to configure.
            response_page_path: Path to the custom error page.
            response_code: HTTP status code to return to the viewer.
            error_caching_min_ttl: Minimum seconds to cache the error.

        Returns:
            Dictionary with confirmation.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)

        if error_code not in VALID_ERROR_CODES:
            raise ValueError(f"Invalid error_code: {error_code}. Must be one of {VALID_ERROR_CODES}")

        if response_page_path is not None:
            if not response_page_path.startswith("/"):
                raise ValueError("response_page_path must start with '/'")
            if response_code is None:
                raise ValueError("response_code is required when response_page_path is set")
        if response_code is not None and response_code not in VALID_RESPONSE_CODES:
            raise ValueError(f"Invalid response_code: {response_code}")
        if response_code is not None and response_page_path is None:
            raise ValueError("response_page_path is required when response_code is set")

        config = self._extract_distribution_config(distribution_id)
        cer_list = config.get("custom_error_responses", [])

        self._validate_error_response_path_covered(distribution_id, response_page_path)

        found = False
        for i, cer in enumerate(cer_list):
            if cer.get("error_code") == error_code:
                cer_list[i] = {
                    "error_code": error_code,
                    "response_page_path": response_page_path,
                    "response_code": response_code,
                    "error_caching_min_ttl": error_caching_min_ttl
                }
                found = True
                break

        if not found:
            cer_list.append({
                "error_code": error_code,
                "response_page_path": response_page_path,
                "response_code": response_code,
                "error_caching_min_ttl": error_caching_min_ttl
            })

        config["custom_error_responses"] = cer_list
        result = self.update_distribution(distribution_id, dist.etag, config)
        return {"message": f"Custom error response for {error_code} configured", "distribution": result["distribution"]}

    @tool
    def list_available_price_classes(self) -> dict:
        """Returns the list of valid price class options.

        Returns:
            Dictionary with the list of price classes.
        """
        return {"price_classes": VALID_PRICE_CLASSES}

    @tool
    def get_distribution_status(self, distribution_id: str) -> dict:
        """Returns only the current deployment status for a distribution.

        Args:
            distribution_id: The ID of the distribution.

        Returns:
            Dictionary with the distribution status.
        """
        self._process_pending()
        dist = self._get_distribution_or_error(distribution_id)
        return {"distribution_id": dist.distribution_id, "status": dist.status}


TOOL_CLASS = CloudFrontCDN
