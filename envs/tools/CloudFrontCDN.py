"""
CloudFrontCDN — AWS CloudFront content delivery network environment.

Entities: Distribution, Origin, CacheBehavior, OriginGroup, ViewerCertificate,
GeoRestriction, CustomErrorResponse, Alias, Invalidation.
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants & reference data
# ---------------------------------------------------------------------------

VALID_COUNTRY_CODES: set = {
    "US", "CA", "GB", "DE", "FR", "JP", "AU", "IN", "BR", "CN",
    "RU", "AE", "SG", "NL", "SE", "CH", "IT", "ES", "KR", "ZA",
}

VALID_ERROR_CODES: set = {400, 403, 404, 405, 414, 416, 500, 502, 503, 504}

VALID_PROTOCOL_VERSIONS: List[str] = [
    "SSLv3", "TLSv1", "TLSv1_2016", "TLSv1.1_2016",
    "TLSv1.2_2018", "TLSv1.2_2019", "TLSv1.2_2021",
    "TLSv1.2_2025", "TLSv1.3_2025",
]

VALID_ORIGIN_SSL_PROTOCOLS: List[str] = [
    "SSLv3", "TLSv1", "TLSv1.1", "TLSv1.2",
]

VALID_AWS_REGIONS: set = {
    "us-east-1", "us-east-2", "us-west-1", "us-west-2",
    "eu-west-1", "eu-central-1", "eu-west-2",
    "ap-southeast-1", "ap-northeast-1", "ap-southeast-2",
}

ID_CHARS: str = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DN_CHARS: str = "0123456789abcdefghijklmnopqrstuvwxyz"

MAX_DISTRIBUTIONS = 500
MAX_ORIGINS = 100
MAX_CACHE_BEHAVIORS = 75
MAX_ORIGIN_GROUPS = 10
MAX_ALIASES = 100
MAX_INVALIDATION_PATHS = 150
MAX_TTL = 31536000
MIN_TTL = 0

PROPAGATION_DELAY_SECONDS = 5

# ---------------------------------------------------------------------------
# Helper: encode integer to base-N string
# ---------------------------------------------------------------------------

def _base_encode(n: int, chars: str, length: int) -> str:
    """Encode *n* as a *length*-character string using *chars* as digits."""
    result = ""
    base = len(chars)
    for _ in range(length):
        result = chars[n % base] + result
        n //= base
    return result


def _next_id(counter: int, prefix: str = "E", length: int = 13) -> str:
    """Generate an ID like E + 13 base-36 characters."""
    return prefix + _base_encode(counter, ID_CHARS, length)


def _next_domain_name(counter: int) -> str:
    """Generate a cloudfront.net domain name."""
    return "d" + _base_encode(counter, DN_CHARS, 13) + ".cloudfront.net"


def _next_etag(version: int) -> str:
    """Generate an ETag string."""
    return f"ETAGv{version}"


def _advance_time(current_time: str, seconds: int = 1) -> str:
    """Return *current_time* plus *seconds* as an ISO-8601 UTC string."""
    dt = datetime.strptime(current_time, "%Y-%m-%dT%H:%M:%SZ")
    dt += timedelta(seconds=seconds)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Nested configuration models
# ---------------------------------------------------------------------------

class CustomOriginConfig(BaseModel):
    """Configuration for a custom HTTP/S origin."""
    http_port: int = Field(default=80, ge=1, le=65535, description="HTTP port for custom origin")
    https_port: int = Field(default=443, ge=1, le=65535, description="HTTPS port for custom origin")
    origin_protocol_policy: str = Field(default="match-viewer",
                                        description="Protocol for connecting to origin: http-only, match-viewer, https-only")
    origin_read_timeout: int = Field(default=30, ge=1, le=120, description="Origin read timeout in seconds")
    origin_keepalive_timeout: int = Field(default=5, ge=1, le=300, description="Keep-alive timeout in seconds")
    ip_address_type: str = Field(default="ipv4", description="IP protocol for origin connection: ipv4, ipv6, dualstack")
    origin_ssl_protocols: List[str] = Field(default=["TLSv1.2"],
                                            description="Allowed SSL protocols for origin connection")


class S3OriginConfig(BaseModel):
    """Configuration for an S3 origin."""
    origin_access_identity: Optional[str] = Field(default=None, description="OAI for S3 bucket access")


# ---------------------------------------------------------------------------
# Entity models
# ---------------------------------------------------------------------------

class Origin(BaseModel):
    """A content source for the distribution."""
    origin_id: str = Field(..., description="Logical identifier unique within the distribution (1-64 chars)")
    distribution_id: str = Field(default="", description="Parent distribution ID")
    domain_name: str = Field(..., description="Origin server domain name")
    origin_path: str = Field(default="", description="Optional path appended to origin domain; must start with / if set")
    connection_attempts: int = Field(default=3, ge=1, le=3, description="Number of connection attempts")
    connection_timeout: int = Field(default=10, ge=1, le=10, description="Connection timeout in seconds")
    origin_shield_enabled: bool = Field(default=False, description="Whether Origin Shield is enabled")
    origin_shield_region: Optional[str] = Field(default=None, description="AWS region for Origin Shield")
    custom_origin_config: Optional[CustomOriginConfig] = Field(default=None, description="Custom origin settings")
    s3_origin_config: Optional[S3OriginConfig] = Field(default=None, description="S3 origin settings")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class CacheBehavior(BaseModel):
    """Controls how requests matching a path pattern are handled."""
    cache_behavior_id: str = Field(default="", description="Auto-generated unique identifier")
    distribution_id: str = Field(default="", description="Parent distribution ID")
    path_pattern: str = Field(..., description="URL path pattern, e.g. /images/*")
    target_origin_id: str = Field(..., description="Origin ID to route matching requests to")
    viewer_protocol_policy: str = Field(default="redirect-to-https",
                                        description="Protocol viewers must use: allow-all, https-only, redirect-to-https")
    allowed_methods: List[str] = Field(default=["GET", "HEAD"],
                                       description="HTTP methods to forward")
    cached_methods: List[str] = Field(default=["GET", "HEAD"],
                                      description="Methods that can be cached")
    compress: bool = Field(default=False, description="Enable automatic compression")
    default_ttl: int = Field(default=86400, ge=MIN_TTL, le=MAX_TTL, description="Default TTL in seconds")
    min_ttl: int = Field(default=0, ge=MIN_TTL, le=MAX_TTL, description="Minimum TTL in seconds")
    max_ttl: int = Field(default=MAX_TTL, ge=MIN_TTL, le=MAX_TTL, description="Maximum TTL in seconds")
    smooth_streaming: bool = Field(default=False, description="Enable Smooth Streaming")
    field_level_encryption_id: Optional[str] = Field(default=None, description="Field-level encryption config ID")
    response_headers_policy_id: Optional[str] = Field(default=None, description="Response headers policy ID")
    trusted_key_groups: List[str] = Field(default=[], description="Key groups for signed URL verification (max 4)")
    is_default: bool = Field(default=False, description="Whether this is the default cache behavior")


class OriginGroup(BaseModel):
    """A failover group containing a primary and secondary origin."""
    origin_group_id: str = Field(default="", description="Auto-generated unique identifier")
    distribution_id: str = Field(default="", description="Parent distribution ID")
    origin_group_name: str = Field(..., description="Logical name unique within distribution (1-64 chars)")
    primary_origin_id: str = Field(..., description="Primary origin ID")
    secondary_origin_id: str = Field(..., description="Failover origin ID")
    failover_status_codes: List[int] = Field(default=[500, 502, 503, 504],
                                             description="Status codes triggering failover")
    selection_criteria: str = Field(default="default",
                                    description="How origins are selected: default or media-quality-based")


class ViewerCertificate(BaseModel):
    """SSL/TLS configuration for viewer connections."""
    distribution_id: str = Field(default="", description="Parent distribution ID")
    certificate_source: str = Field(default="cloudfront",
                                    description="Where the certificate comes from: cloudfront, acm, iam")
    acm_certificate_arn: Optional[str] = Field(default=None, description="ACM certificate ARN (must be us-east-1)")
    iam_certificate_id: Optional[str] = Field(default=None, description="IAM certificate ID")
    cloudfront_default_certificate: bool = Field(default=True,
                                                 description="Use CloudFront default certificate")
    ssl_support_method: str = Field(default="sni-only",
                                    description="How clients connect via HTTPS: sni-only, vip, static-ip")
    minimum_protocol_version: str = Field(default="TLSv1.2_2021",
                                          description="Minimum SSL/TLS version")
    certificate: Optional[str] = Field(default=None, description="Deprecated legacy certificate field")


class GeoRestriction(BaseModel):
    """Country-level access controls."""
    distribution_id: str = Field(default="", description="Parent distribution ID")
    restriction_type: str = Field(default="none",
                                  description="Type: none, whitelist, or blacklist")
    locations: List[str] = Field(default=[], description="ISO 3166-1 alpha-2 uppercase country codes")


class CustomErrorResponse(BaseModel):
    """Custom error page configuration for HTTP errors."""
    distribution_id: str = Field(default="", description="Parent distribution ID")
    error_code: int = Field(..., description="HTTP error code to handle")
    response_page_path: Optional[str] = Field(default=None, description="Path to custom error page")
    response_code: Optional[str] = Field(default=None, description="HTTP code to return to viewer (200,400,403,404,500)")
    error_caching_min_ttl: int = Field(default=300, ge=MIN_TTL, le=MAX_TTL,
                                       description="Minimum seconds to cache error responses")


class Alias(BaseModel):
    """An alternate domain name for the distribution."""
    distribution_id: str = Field(default="", description="Parent distribution ID")
    cname: str = Field(..., description="Alternate domain name, e.g. www.example.com")


class Invalidation(BaseModel):
    """A request to remove cached objects from edge locations."""
    invalidation_id: str = Field(default="", description="Auto-generated unique identifier")
    distribution_id: str = Field(default="", description="Parent distribution ID")
    caller_reference: str = Field(..., description="Idempotency token")
    paths: List[str] = Field(..., description="Object paths to invalidate")
    status: str = Field(default="InProgress", description="Processing status: InProgress or Completed")
    create_time: str = Field(default="", description="ISO 8601 creation timestamp")


# ---------------------------------------------------------------------------
# Main distribution model
# ---------------------------------------------------------------------------

class Distribution(BaseModel):
    """A CloudFront distribution."""
    distribution_id: str = Field(default="", description="Unique identifier E[0-9A-Z]{13}")
    arn: str = Field(default="", description="Amazon Resource Name")
    caller_reference: str = Field(..., description="Idempotency token (1-128 chars)")
    domain_name: str = Field(default="", description="CloudFront domain name")
    status: str = Field(default="InProgress", description="Deployment status: InProgress or Deployed")
    enabled: bool = Field(..., description="Whether the distribution is accepting requests")
    comment: str = Field(default="", description="Description (max 128 chars)")
    default_root_object: str = Field(default="", description="Default object for root URL")
    http_version: str = Field(default="http2",
                              description="HTTP versions supported: http1.1, http2, http3, http2and3")
    is_ipv6_enabled: bool = Field(default=True, description="Whether to respond to IPv6 DNS requests")
    price_class: str = Field(default="PriceClass_All",
                             description="Price class: PriceClass_100, PriceClass_200, PriceClass_All")
    web_acl_id: Optional[str] = Field(default=None, description="WAF web ACL identifier/ARN")
    etag: str = Field(default="", description="Version identifier for concurrency control")
    in_progress_invalidation_batches: int = Field(default=0, ge=0,
                                                  description="Count of ongoing invalidation requests")
    last_modified_time: str = Field(default="", description="ISO 8601 last modification timestamp")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")

    # Nested entities
    origins: List[Origin] = Field(default=[], description="Origins for this distribution")
    default_cache_behavior: Optional[CacheBehavior] = Field(default=None, description="Default cache behavior")
    cache_behaviors: List[CacheBehavior] = Field(default=[], description="Additional cache behaviors")
    origin_groups: List[OriginGroup] = Field(default=[], description="Origin failover groups")
    viewer_certificate: Optional[ViewerCertificate] = Field(default=None, description="SSL/TLS certificate config")
    geo_restriction: GeoRestriction = Field(default_factory=lambda: GeoRestriction(distribution_id=""),
                                            description="Geo restriction config")
    custom_error_responses: List[CustomErrorResponse] = Field(default=[], description="Custom error page configs")
    aliases: List[Alias] = Field(default=[], description="Alternate domain names")
    invalidations: List[Invalidation] = Field(default=[], description="Cache invalidation requests")


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------

class CloudFrontCDNScenario(BaseModel):
    """Top-level scenario model holding the full CloudFront CDN state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    distributions: Dict[str, Distribution] = Field(default={}, description="Distributions keyed by distribution_id")
    caller_references: Dict[str, str] = Field(default={}, description="caller_reference -> distribution_id mapping")
    aliases_map: Dict[str, str] = Field(default={}, description="cname -> distribution_id mapping")
    id_counter: int = Field(default=0, ge=0, description="Counter for generating deterministic IDs")
    etag_counter: int = Field(default=0, ge=0, description="Counter for generating ETags")


DATABASE_SCHEMA = [
    CustomOriginConfig,
    S3OriginConfig,
    Origin,
    CacheBehavior,
    OriginGroup,
    ViewerCertificate,
    GeoRestriction,
    CustomErrorResponse,
    Alias,
    Invalidation,
    Distribution,
    CloudFrontCDNScenario,
]


# ===================================================================
# Environment class
# ===================================================================

class CloudFrontCDN:
    """AWS CloudFront content delivery network environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CloudFrontCDNScenario(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _advance_time(self, seconds: int = 1) -> None:
        """Advance the current_time by *seconds*."""
        self.config.current_time = _advance_time(self.config.current_time, seconds)

    def _now(self) -> str:
        """Return the current time string."""
        return self.config.current_time

    def _next_distribution_id(self) -> str:
        self.config.id_counter += 1
        return _next_id(self.config.id_counter, "E", 13)

    def _next_invalidation_id(self) -> str:
        self.config.id_counter += 1
        return _next_id(self.config.id_counter, "I", 15)

    def _next_cache_behavior_id(self) -> str:
        self.config.id_counter += 1
        return _next_id(self.config.id_counter, "CB", 13)

    def _next_origin_group_id(self) -> str:
        self.config.id_counter += 1
        return _next_id(self.config.id_counter, "OG", 13)

    def _next_etag(self) -> str:
        self.config.etag_counter += 1
        return _next_etag(self.config.etag_counter)

    def _propagate_distributions(self) -> None:
        """Transition 'InProgress' distributions to 'Deployed' after propagation delay."""
        for dist in self.config.distributions.values():
            if dist.status == "InProgress":
                try:
                    modified = datetime.strptime(dist.last_modified_time, "%Y-%m-%dT%H:%M:%SZ")
                    now = datetime.strptime(self.config.current_time, "%Y-%m-%dT%H:%M:%SZ")
                    if (now - modified).total_seconds() >= PROPAGATION_DELAY_SECONDS:
                        dist.status = "Deployed"
                except (ValueError, TypeError):
                    pass

    def _get_distribution(self, distribution_id: str) -> Distribution:
        """Get distribution or raise NoSuchDistribution, applying status propagation."""
        self._propagate_distributions()
        dist = self.config.distributions.get(distribution_id)
        if dist is None:
            raise ValueError(f"NoSuchDistribution: Distribution {distribution_id} not found")
        return dist

    def _validate_origin_refs(self, origins: List[Origin], origin_groups: List[OriginGroup],
                               cache_behaviors: List[CacheBehavior]) -> None:
        """Validate that all origin references in cache behaviors and origin groups exist."""
        origin_ids = {o.origin_id for o in origins}

        for cb in cache_behaviors:
            if cb.target_origin_id not in origin_ids:
                raise ValueError(
                    f"InvalidArgument: Cache behavior path_pattern='{cb.path_pattern}' references "
                    f"target_origin_id='{cb.target_origin_id}' which does not match any origin"
                )

        for og in origin_groups:
            if og.primary_origin_id not in origin_ids:
                raise ValueError(
                    f"InvalidArgument: Origin group '{og.origin_group_name}' references "
                    f"primary_origin_id='{og.primary_origin_id}' which does not exist"
                )
            if og.secondary_origin_id not in origin_ids:
                raise ValueError(
                    f"InvalidArgument: Origin group '{og.origin_group_name}' references "
                    f"secondary_origin_id='{og.secondary_origin_id}' which does not exist"
                )
            if og.primary_origin_id == og.secondary_origin_id:
                raise ValueError(
                    f"InvalidArgument: Origin group '{og.origin_group_name}' has identical "
                    f"primary and secondary origin IDs: {og.primary_origin_id}"
                )

    def _validate_aliases(self, aliases: List[str], exclude_dist_id: Optional[str] = None) -> None:
        """Validate CNAMEs are not already used by other distributions."""
        for cname in aliases:
            if cname in self.config.aliases_map:
                existing = self.config.aliases_map[cname]
                if exclude_dist_id is None or existing != exclude_dist_id:
                    raise ValueError(
                        f"CNAMEAlreadyExists: The CNAME '{cname}' is already associated "
                        f"with distribution {existing}"
                    )

    def _validate_country_codes(self, locations: List[str]) -> None:
        """Validate all location codes are valid ISO 3166-1 alpha-2 codes."""
        for loc in locations:
            if loc not in VALID_COUNTRY_CODES:
                raise ValueError(
                    f"InvalidArgument: Country code '{loc}' is not a valid ISO 3166-1 alpha-2 code"
                )

    def _validate_ttl_order(self, min_ttl: int, default_ttl: int, max_ttl: int) -> None:
        """Validate TTL ordering: min <= default <= max."""
        if not (min_ttl <= default_ttl <= max_ttl):
            raise ValueError(
                f"InvalidArgument: TTL values must satisfy min_ttl ({min_ttl}) <= "
                f"default_ttl ({default_ttl}) <= max_ttl ({max_ttl})"
            )

    def _config_dict_from_distribution(self, dist: Distribution) -> dict:
        """Extract the mutable configuration portion from a Distribution."""
        return {
            "caller_reference": dist.caller_reference,
            "comment": dist.comment,
            "default_root_object": dist.default_root_object,
            "http_version": dist.http_version,
            "is_ipv6_enabled": dist.is_ipv6_enabled,
            "price_class": dist.price_class,
            "web_acl_id": dist.web_acl_id,
            "enabled": dist.enabled,
            "origins": [o.model_dump() for o in dist.origins],
            "default_cache_behavior": dist.default_cache_behavior.model_dump() if dist.default_cache_behavior else None,
            "cache_behaviors": [cb.model_dump() for cb in dist.cache_behaviors],
            "origin_groups": [og.model_dump() for og in dist.origin_groups],
            "viewer_certificate": dist.viewer_certificate.model_dump() if dist.viewer_certificate else None,
            "aliases": [a.cname for a in dist.aliases],
            "geo_restriction": dist.geo_restriction.model_dump(),
            "custom_error_responses": [cer.model_dump() for cer in dist.custom_error_responses],
        }

    def _build_distribution_from_config(self, config: dict, distribution_id: str,
                                         caller_reference: str, domain_name: str,
                                         etag: str, created_at: str, last_modified_time: str,
                                         status: str = "InProgress") -> Distribution:
        """Build a Distribution from a configuration dict (used in create and update)."""
        origins_data = config.get("origins", [])
        origins = []
        for od in origins_data:
            origin = Origin(**od)
            origin.distribution_id = distribution_id
            origin.created_at = created_at
            # Validate origin_shield
            if origin.origin_shield_enabled:
                if not origin.origin_shield_region:
                    raise ValueError(
                        "InvalidArgument: Origin Shield is enabled but origin_shield_region is not specified"
                    )
                if origin.origin_shield_region not in VALID_AWS_REGIONS:
                    raise ValueError(
                        f"InvalidArgument: origin_shield_region '{origin.origin_shield_region}' is not a valid AWS region"
                    )
            else:
                if origin.origin_shield_region is not None:
                    raise ValueError(
                        "InvalidArgument: Origin Shield is disabled but origin_shield_region is specified"
                    )
            # Validate origin_path
            if origin.origin_path and not origin.origin_path.startswith("/"):
                raise ValueError(
                    f"InvalidArgument: origin_path '{origin.origin_path}' must start with '/' if set"
                )
            origins.append(origin)

        # Default cache behavior
        default_cb_data = config.get("default_cache_behavior")
        if default_cb_data is None:
            raise ValueError("InvalidArgument: default_cache_behavior is required")
        default_cb = CacheBehavior(**default_cb_data)
        default_cb.cache_behavior_id = self._next_cache_behavior_id()
        default_cb.distribution_id = distribution_id
        default_cb.path_pattern = "*"
        default_cb.is_default = True
        self._validate_ttl_order(default_cb.min_ttl, default_cb.default_ttl, default_cb.max_ttl)

        # Cache behaviors
        cbs_data = config.get("cache_behaviors", [])
        cache_behaviors = []
        for cbd in cbs_data:
            cb = CacheBehavior(**cbd)
            cb.cache_behavior_id = self._next_cache_behavior_id()
            cb.distribution_id = distribution_id
            cb.is_default = False
            if cb.path_pattern == "*":
                raise ValueError(
                    "InvalidArgument: Path pattern '*' is reserved for the default cache behavior"
                )
            self._validate_ttl_order(cb.min_ttl, cb.default_ttl, cb.max_ttl)
            cache_behaviors.append(cb)

        # Origin groups
        og_data = config.get("origin_groups", [])
        origin_groups = []
        for ogd in og_data:
            og = OriginGroup(**ogd)
            og.origin_group_id = self._next_origin_group_id()
            og.distribution_id = distribution_id
            # Validate failover codes
            for code in og.failover_status_codes:
                if code not in {400, 403, 404, 416, 500, 502, 503, 504}:
                    raise ValueError(
                        f"InvalidArgument: Invalid failover status code {code}"
                    )
            origin_groups.append(og)

        # Combine all cache behaviors for validation
        all_cbs = cache_behaviors + [default_cb]
        # Re-validate origin refs including origin groups
        self._validate_origin_refs(origins, origin_groups, all_cbs)

        # Aliases
        aliases_list = config.get("aliases", [])
        aliases = [Alias(cname=cname, distribution_id=distribution_id) for cname in aliases_list]
        if len(aliases) > MAX_ALIASES:
            raise ValueError(f"InvalidArgument: Too many aliases ({len(aliases)}), max is {MAX_ALIASES}")

        # Viewer certificate
        vc_data = config.get("viewer_certificate")
        if vc_data is not None:
            viewer_cert = ViewerCertificate(**vc_data)
            viewer_cert.distribution_id = distribution_id
        else:
            viewer_cert = None

        # Apply Alias-SSL coupling rule (G38)
        if aliases_list:
            if viewer_cert is None:
                raise ValueError(
                    "InvalidViewerCertificate: The distribution has aliases (CNAMEs) but no viewer certificate was provided"
                )
            if viewer_cert.certificate_source == "cloudfront" and viewer_cert.cloudfront_default_certificate:
                raise ValueError(
                    "InvalidViewerCertificate: A distribution with aliases cannot use the "
                    "CloudFront default certificate; provide an ACM or IAM certificate"
                )
        else:
            # No aliases: use default cert
            if viewer_cert is None:
                viewer_cert = ViewerCertificate(
                    distribution_id=distribution_id,
                    certificate_source="cloudfront",
                    cloudfront_default_certificate=True,
                    ssl_support_method="sni-only",
                    minimum_protocol_version="TLSv1.2_2021",
                )

        # Validate ACM cert region
        if viewer_cert and viewer_cert.certificate_source == "acm" and viewer_cert.acm_certificate_arn:
            if "us-east-1" not in viewer_cert.acm_certificate_arn:
                raise ValueError(
                    "InvalidViewerCertificate: ACM certificate must be in us-east-1 region"
                )

        # Validate minimum_protocol_version
        if viewer_cert and viewer_cert.minimum_protocol_version not in VALID_PROTOCOL_VERSIONS:
            raise ValueError(
                f"InvalidArgument: Invalid minimum_protocol_version '{viewer_cert.minimum_protocol_version}'"
            )

        # Geo restriction
        geo_data = config.get("geo_restriction", {"restriction_type": "none", "locations": []})
        geo_restriction = GeoRestriction(**geo_data)
        geo_restriction.distribution_id = distribution_id

        if geo_restriction.restriction_type not in ("none", "whitelist", "blacklist"):
            raise ValueError(
                f"InvalidArgument: Invalid restriction_type '{geo_restriction.restriction_type}'"
            )
        if geo_restriction.restriction_type == "none" and geo_restriction.locations:
            raise ValueError(
                "InvalidArgument: restriction_type is 'none' but locations are specified"
            )
        if geo_restriction.restriction_type != "none":
            self._validate_country_codes(geo_restriction.locations)

        # Custom error responses
        cer_list_data = config.get("custom_error_responses", [])
        custom_error_responses = []
        for cerd in cer_list_data:
            cer = CustomErrorResponse(**cerd)
            cer.distribution_id = distribution_id
            if cer.error_code not in VALID_ERROR_CODES:
                raise ValueError(
                    f"InvalidArgument: Invalid error_code {cer.error_code}; "
                    f"must be one of {sorted(VALID_ERROR_CODES)}"
                )
            # Validate response_page_path / response_code coupling
            if cer.response_page_path is not None and cer.response_code is None:
                raise ValueError(
                    "InvalidArgument: response_page_path is set but response_code is missing"
                )
            if cer.response_code is not None and cer.response_page_path is None:
                raise ValueError(
                    "InvalidArgument: response_code is set but response_page_path is missing"
                )
            if cer.response_page_path and not cer.response_page_path.startswith("/"):
                raise ValueError(
                    f"InvalidArgument: response_page_path '{cer.response_page_path}' must start with '/'"
                )
            custom_error_responses.append(cer)

        # Build distribution
        dist = Distribution(
            distribution_id=distribution_id,
            arn=f"arn:aws:cloudfront::123456789012:distribution/{distribution_id}",
            caller_reference=caller_reference,
            domain_name=domain_name,
            status=status,
            enabled=config.get("enabled", True),
            comment=config.get("comment", ""),
            default_root_object=config.get("default_root_object", ""),
            http_version=config.get("http_version", "http2"),
            is_ipv6_enabled=config.get("is_ipv6_enabled", True),
            price_class=config.get("price_class", "PriceClass_All"),
            web_acl_id=config.get("web_acl_id"),
            etag=etag,
            in_progress_invalidation_batches=0,
            last_modified_time=last_modified_time,
            created_at=created_at,
            origins=origins,
            default_cache_behavior=default_cb,
            cache_behaviors=cache_behaviors,
            origin_groups=origin_groups,
            viewer_certificate=viewer_cert,
            geo_restriction=geo_restriction,
            custom_error_responses=custom_error_responses,
            aliases=aliases,
            invalidations=[],
        )

        return dist

    def _update_and_register_aliases(self, dist: Distribution, old_dist: Optional[Distribution] = None) -> None:
        """Update the aliases_map: remove old aliases and register new ones."""
        if old_dist is not None:
            for alias in old_dist.aliases:
                self.config.aliases_map.pop(alias.cname, None)
        for alias in dist.aliases:
            self.config.aliases_map[alias.cname] = dist.distribution_id

    def _distribution_to_response(self, dist: Distribution) -> dict:
        """Convert a Distribution to a response dict with ETag."""
        d = dist.model_dump()
        d["etag"] = dist.etag
        return d

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def create_distribution(
        self,
        caller_reference: str,
        enabled: bool,
        origins: list,
        default_cache_behavior: dict,
        comment: str = "",
        default_root_object: str = "",
        http_version: str = "http2",
        is_ipv6_enabled: bool = True,
        price_class: str = "PriceClass_All",
        web_acl_id: Optional[str] = None,
        cache_behaviors: Optional[list] = None,
        origin_groups: Optional[list] = None,
        viewer_certificate: Optional[dict] = None,
        aliases: Optional[list] = None,
        geo_restriction: Optional[dict] = None,
        custom_error_responses: Optional[list] = None,
    ) -> dict:
        """Create a new CloudFront distribution.

        Args:
            caller_reference: Unique idempotency token (1-128 chars).
            enabled: Whether the distribution is accepting requests.
            origins: List of origin config dicts (at least 1, max 100).
            default_cache_behavior: Default cache behavior config dict.
            comment: Description (max 128 chars).
            default_root_object: Default object for root URL.
            http_version: HTTP versions supported.
            is_ipv6_enabled: IPv6 support.
            price_class: Price class.
            web_acl_id: WAF web ACL ID or ARN.
            cache_behaviors: Additional cache behavior configs.
            origin_groups: Origin failover group configs.
            viewer_certificate: SSL/TLS cert config.
            aliases: Alternate domain names (CNAMEs).
            geo_restriction: Geo restriction config.
            custom_error_responses: Custom error page configs.

        Returns:
            The created Distribution object with ETag.

        Raises:
            ValueError with error code on failure.
        """
        # Check caller_reference uniqueness (G1)
        if caller_reference in self.config.caller_references:
            raise ValueError(
                "DistributionAlreadyExists: The caller_reference '" +
                caller_reference + "' has already been used for a different distribution"
            )

        # Account limit (G2)
        if len(self.config.distributions) >= MAX_DISTRIBUTIONS:
            raise ValueError(
                f"TooManyDistributions: Account limit of {MAX_DISTRIBUTIONS} distributions reached"
            )

        # Validate origins
        if not origins or len(origins) == 0:
            raise ValueError("InvalidArgument: At least one origin is required")
        if len(origins) > MAX_ORIGINS:  # G5
            raise ValueError(f"TooManyOrigins: Maximum {MAX_ORIGINS} origins per distribution")

        # Validate alias count
        aliases = aliases or []
        if len(aliases) > MAX_ALIASES:
            raise ValueError(f"InvalidArgument: Too many aliases ({len(aliases)}), max is {MAX_ALIASES}")

        # Check CNAME exclusivity (G4)
        self._validate_aliases(aliases)

        # Validate cache behavior count (G6)
        cache_behaviors = cache_behaviors or []
        if 1 + len(cache_behaviors) > MAX_CACHE_BEHAVIORS:
            raise ValueError(
                f"TooManyCacheBehaviors: Maximum {MAX_CACHE_BEHAVIORS} cache behaviors per distribution "
                f"(including default)"
            )

        # Validate origin groups count
        origin_groups = origin_groups or []
        if len(origin_groups) > MAX_ORIGIN_GROUPS:
            raise ValueError(f"TooManyOriginGroups: Maximum {MAX_ORIGIN_GROUPS} origin groups per distribution")

        # Build config dict
        config = {
            "caller_reference": caller_reference,
            "comment": comment,
            "default_root_object": default_root_object,
            "http_version": http_version,
            "is_ipv6_enabled": is_ipv6_enabled,
            "price_class": price_class,
            "web_acl_id": web_acl_id,
            "enabled": enabled,
            "origins": origins,
            "default_cache_behavior": default_cache_behavior,
            "cache_behaviors": cache_behaviors,
            "origin_groups": origin_groups,
            "viewer_certificate": viewer_certificate,
            "aliases": aliases,
            "geo_restriction": geo_restriction or {"restriction_type": "none", "locations": []},
            "custom_error_responses": custom_error_responses or [],
        }

        # Snapshot counters to allow rollback on failure (atomicity)
        saved_id_counter = self.config.id_counter
        saved_etag_counter = self.config.etag_counter
        saved_time = self.config.current_time

        try:
            # Advance time and generate IDs
            self._advance_time()
            now = self._now()
            distribution_id = self._next_distribution_id()
            # Use a hash-like value from distribution_id for domain name determinism
            distribution_id_hash = sum(ord(c) for c in distribution_id)
            domain_name = _next_domain_name(distribution_id_hash)
            etag = self._next_etag()

            # Build distribution
            dist = self._build_distribution_from_config(
                config, distribution_id, caller_reference, domain_name,
                etag, now, now, status="InProgress",
            )

            # Validate comment length
            if len(dist.comment) > 128:
                raise ValueError("InvalidArgument: Comment must be at most 128 characters")

            # Register
            self.config.distributions[distribution_id] = dist
            self.config.caller_references[caller_reference] = distribution_id
            self._update_and_register_aliases(dist)
        except ValueError:
            # Rollback counters and time on failure (atomicity guarantee)
            self.config.id_counter = saved_id_counter
            self.config.etag_counter = saved_etag_counter
            self.config.current_time = saved_time
            raise

        return self._distribution_to_response(dist)

    @tool
    def get_distribution(self, distribution_id: str) -> dict:
        """Retrieve a distribution's full details.

        Args:
            distribution_id: Distribution ID.

        Returns:
            Distribution object with ETag.

        Raises:
            ValueError: NoSuchDistribution.
        """
        dist = self._get_distribution(distribution_id)
        return self._distribution_to_response(dist)

    @tool
    def get_distribution_config(self, distribution_id: str) -> dict:
        """Retrieve a distribution's configuration (without read-only fields).

        Args:
            distribution_id: Distribution ID.

        Returns:
            DistributionConfig dict with ETag.

        Raises:
            ValueError: NoSuchDistribution.
        """
        dist = self._get_distribution(distribution_id)
        config = self._config_dict_from_distribution(dist)
        config["etag"] = dist.etag
        return config

    @tool
    def update_distribution(self, distribution_id: str, if_match: str, distribution_config: dict) -> dict:
        """Update a distribution's configuration.

        Args:
            distribution_id: Distribution ID.
            if_match: Current ETag from get_distribution.
            distribution_config: Full updated DistributionConfig dict (excluding read-only fields).

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidIfMatchVersion, or other validation errors.
        """
        dist = self._get_distribution(distribution_id)

        # ETag check (G9, G10)
        if dist.etag != if_match:
            raise ValueError(
                f"InvalidIfMatchVersion: The ETag '{if_match}' does not match the current ETag '{dist.etag}'"
            )

        # Get the config from the user
        config = distribution_config

        # Validate fields
        if len(config.get("comment", "")) > 128:
            raise ValueError("InvalidArgument: Comment must be at most 128 characters")

        # Validate origins (G11)
        origins_data = config.get("origins", [])
        if len(origins_data) > MAX_ORIGINS:
            raise ValueError(f"TooManyOrigins: Maximum {MAX_ORIGINS} origins per distribution")

        # Validate cache behaviors (G12)
        cache_behaviors_data = config.get("cache_behaviors", [])
        if 1 + len(cache_behaviors_data) > MAX_CACHE_BEHAVIORS:
            raise ValueError(
                f"TooManyCacheBehaviors: Maximum {MAX_CACHE_BEHAVIORS} cache behaviors per distribution"
            )

        # Validate origin groups
        og_data = config.get("origin_groups", [])
        if len(og_data) > MAX_ORIGIN_GROUPS:
            raise ValueError(f"TooManyOriginGroups: Maximum {MAX_ORIGIN_GROUPS} origin groups per distribution")

        # Validate aliases (G13)
        aliases_list = config.get("aliases", [])
        if len(aliases_list) > MAX_ALIASES:
            raise ValueError(f"InvalidArgument: Too many aliases ({len(aliases_list)}), max is {MAX_ALIASES}")
        self._validate_aliases(aliases_list, exclude_dist_id=distribution_id)

        # Snapshot counters to allow rollback on failure (atomicity)
        saved_etag_counter = self.config.etag_counter
        saved_time = self.config.current_time

        try:
            # Advance time
            self._advance_time()
            now = self._now()
            new_etag = self._next_etag()

            # Remember old aliases for cleanup
            old_dist = dist

            # Build updated distribution (preserve read-only fields)
            new_dist = self._build_distribution_from_config(
                config,
                distribution_id=distribution_id,
                caller_reference=config.get("caller_reference", dist.caller_reference),
                domain_name=dist.domain_name,
                etag=new_etag,
                created_at=dist.created_at,
                last_modified_time=now,
                status="InProgress",
            )
            # Preserve invalidations
            new_dist.invalidations = old_dist.invalidations
            new_dist.in_progress_invalidation_batches = old_dist.in_progress_invalidation_batches

            # Replace in state
            self.config.distributions[distribution_id] = new_dist
            self._update_and_register_aliases(new_dist, old_dist)
        except ValueError:
            # Rollback counters and time on failure (atomicity guarantee)
            self.config.etag_counter = saved_etag_counter
            self.config.current_time = saved_time
            raise

        return self._distribution_to_response(new_dist)

    @tool
    def delete_distribution(self, distribution_id: str, if_match: str) -> dict:
        """Delete a disabled distribution.

        Args:
            distribution_id: Distribution ID.
            if_match: Current ETag.

        Returns:
            Confirmation dict.

        Raises:
            ValueError: NoSuchDistribution, DistributionNotDisabled, InvalidIfMatchVersion.
        """
        dist = self._get_distribution(distribution_id)

        if dist.etag != if_match:  # G17
            raise ValueError(
                f"InvalidIfMatchVersion: The ETag '{if_match}' does not match the current ETag '{dist.etag}'"
            )

        if dist.enabled:  # G15
            raise ValueError(
                "DistributionNotDisabled: The distribution must be disabled before it can be deleted"
            )

        # Clean up aliases
        for alias in dist.aliases:
            self.config.aliases_map.pop(alias.cname, None)

        # Remove caller_reference
        self.config.caller_references.pop(dist.caller_reference, None)

        # Remove distribution
        self.config.distributions.pop(distribution_id)

        self._advance_time()

        return {"status": "deleted", "distribution_id": distribution_id}

    @tool
    def enable_distribution(self, distribution_id: str) -> dict:
        """Enable a disabled distribution.

        Args:
            distribution_id: Distribution ID.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution or update_distribution errors.
        """
        dist = self._get_distribution(distribution_id)
        config = self._config_dict_from_distribution(dist)
        config["enabled"] = True
        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def disable_distribution(self, distribution_id: str) -> dict:
        """Disable a distribution.

        Args:
            distribution_id: Distribution ID.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution or update_distribution errors.
        """
        dist = self._get_distribution(distribution_id)
        config = self._config_dict_from_distribution(dist)
        config["enabled"] = False
        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def list_distributions(self, max_items: int = 20, marker: Optional[str] = None) -> dict:
        """List all distributions with optional pagination.

        Args:
            max_items: Max items to return (1-100).
            marker: Pagination marker from previous response.

        Returns:
            Dict with 'items' (list of distribution summaries) and optional 'next_marker'.
        """
        max_items = max(1, min(100, max_items))

        # Propagate status before listing
        self._propagate_distributions()

        # Sort distribution IDs for deterministic ordering
        sorted_ids = sorted(self.config.distributions.keys())

        start_idx = 0
        if marker is not None:
            try:
                start_idx = sorted_ids.index(marker) + 1
            except ValueError:
                start_idx = len(sorted_ids)

        selected_ids = sorted_ids[start_idx:start_idx + max_items]
        items = []
        for did in selected_ids:
            dist = self.config.distributions[did]
            items.append({
                "distribution_id": dist.distribution_id,
                "arn": dist.arn,
                "domain_name": dist.domain_name,
                "status": dist.status,
                "enabled": dist.enabled,
                "comment": dist.comment,
                "price_class": dist.price_class,
                "last_modified_time": dist.last_modified_time,
            })

        result = {"items": items}
        if start_idx + max_items < len(sorted_ids):
            result["next_marker"] = sorted_ids[start_idx + max_items]

        return result

    @tool
    def create_invalidation(self, distribution_id: str, caller_reference: str, paths: list) -> dict:
        """Create a cache invalidation request.

        Args:
            distribution_id: Distribution ID.
            caller_reference: Unique idempotency token.
            paths: Paths to invalidate, each starting with '/'.

        Returns:
            Invalidation object.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument, InvalidationBatchAlreadyExists,
                       TooManyInvalidationsInProgress.
        """
        dist = self._get_distribution(distribution_id)

        # Validate paths
        if not paths:
            raise ValueError("InvalidArgument: At least one path is required")
        if len(paths) > MAX_INVALIDATION_PATHS:  # G29
            raise ValueError(
                f"InvalidArgument: Maximum {MAX_INVALIDATION_PATHS} paths per invalidation request"
            )
        for p in paths:
            if not isinstance(p, str) or not p.startswith("/"):
                raise ValueError(f"InvalidArgument: Each path must start with '/', got '{p}'")

        # Wildcard count check (G30)
        wildcard_count = sum(1 for p in paths if "*" in p)
        if wildcard_count > 1:
            raise ValueError(
                "InvalidArgument: At most 1 wildcard path allowed per invalidation request"
            )

        # Check caller_reference reuse (G27, G28)
        for inv in dist.invalidations:
            if inv.caller_reference == caller_reference:
                if inv.paths == paths:
                    # Idempotent: return existing (G28)
                    return inv.model_dump()
                else:
                    raise ValueError(
                        "InvalidationBatchAlreadyExists: The caller_reference was already used "
                        "with different paths"
                    )

        # Create invalidation
        self._advance_time()
        now = self._now()
        invalidation_id = self._next_invalidation_id()

        inv = Invalidation(
            invalidation_id=invalidation_id,
            distribution_id=distribution_id,
            caller_reference=caller_reference,
            paths=paths,
            status="InProgress",
            create_time=now,
        )

        dist.invalidations.append(inv)
        dist.in_progress_invalidation_batches += 1

        return inv.model_dump()

    @tool
    def get_invalidation(self, distribution_id: str, invalidation_id: str) -> dict:
        """Retrieve an invalidation's status.

        Args:
            distribution_id: Distribution ID.
            invalidation_id: Invalidation ID.

        Returns:
            Invalidation object.

        Raises:
            ValueError: NoSuchDistribution, NoSuchInvalidation.
        """
        dist = self._get_distribution(distribution_id)
        for inv in dist.invalidations:
            if inv.invalidation_id == invalidation_id:
                return inv.model_dump()
        raise ValueError(f"NoSuchInvalidation: Invalidation {invalidation_id} not found in distribution {distribution_id}")

    @tool
    def list_invalidations(self, distribution_id: str, max_items: int = 20,
                            marker: Optional[str] = None) -> dict:
        """List invalidations for a distribution.

        Args:
            distribution_id: Distribution ID.
            max_items: Max items (1-100).
            marker: Pagination marker.

        Returns:
            Dict with 'items' and optional 'next_marker'.

        Raises:
            ValueError: NoSuchDistribution.
        """
        dist = self._get_distribution(distribution_id)
        max_items = max(1, min(100, max_items))

        # Sort invalidation IDs for deterministic ordering
        sorted_invs = sorted(dist.invalidations, key=lambda x: x.invalidation_id)

        start_idx = 0
        if marker is not None:
            for i, inv in enumerate(sorted_invs):
                if inv.invalidation_id == marker:
                    start_idx = i + 1
                    break

        selected = sorted_invs[start_idx:start_idx + max_items]
        items = [inv.model_dump() for inv in selected]

        result = {"items": items}
        if start_idx + max_items < len(sorted_invs):
            result["next_marker"] = sorted_invs[start_idx + max_items].invalidation_id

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
        origin_shield_enabled: bool = False,
        origin_shield_region: Optional[str] = None,
        custom_origin_config: Optional[dict] = None,
        s3_origin_config: Optional[dict] = None,
    ) -> dict:
        """Add an origin to an existing distribution.

        Args:
            distribution_id: Distribution ID.
            domain_name: Origin server domain.
            origin_id: Unique origin ID for this distribution.
            origin_path: Optional path prefix.
            connection_attempts: Connection attempts (1-3).
            connection_timeout: Connection timeout (1-10).
            origin_shield_enabled: Enable Origin Shield.
            origin_shield_region: Region if shield enabled.
            custom_origin_config: Custom origin settings dict.
            s3_origin_config: S3 origin settings dict.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument, TooManyOrigins,
                       update_distribution errors.
        """
        dist = self._get_distribution(distribution_id)

        # Check origin_id uniqueness (G19)
        for o in dist.origins:
            if o.origin_id == origin_id:
                raise ValueError(
                    f"InvalidArgument: Origin with origin_id '{origin_id}' already exists in this distribution"
                )

        # Check max origins (G18)
        if len(dist.origins) >= MAX_ORIGINS:
            raise ValueError(f"TooManyOrigins: Maximum {MAX_ORIGINS} origins per distribution")

        # Build the new origin
        now = self._now()
        new_origin = Origin(
            origin_id=origin_id,
            distribution_id=distribution_id,
            domain_name=domain_name,
            origin_path=origin_path,
            connection_attempts=connection_attempts,
            connection_timeout=connection_timeout,
            origin_shield_enabled=origin_shield_enabled,
            origin_shield_region=origin_shield_region,
            custom_origin_config=CustomOriginConfig(**custom_origin_config) if custom_origin_config else None,
            s3_origin_config=S3OriginConfig(**s3_origin_config) if s3_origin_config else None,
            created_at=now,
        )

        # Validate origin_shield (G39, G40)
        if new_origin.origin_shield_enabled:
            if not new_origin.origin_shield_region:
                raise ValueError(
                    "InvalidArgument: Origin Shield is enabled but origin_shield_region is not specified"
                )
            if new_origin.origin_shield_region not in VALID_AWS_REGIONS:
                raise ValueError(
                    f"InvalidArgument: origin_shield_region '{new_origin.origin_shield_region}' is not a valid AWS region"
                )
        else:
            if new_origin.origin_shield_region is not None:
                raise ValueError(
                    "InvalidArgument: Origin Shield is disabled but origin_shield_region is specified"
                )

        # Get config, add origin, update
        config = self._config_dict_from_distribution(dist)
        config["origins"].append(new_origin.model_dump())

        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def update_origin(
        self,
        distribution_id: str,
        origin_id: str,
        domain_name: str,
        origin_path: str = "",
        connection_attempts: int = 3,
        connection_timeout: int = 10,
        origin_shield_enabled: bool = False,
        origin_shield_region: Optional[str] = None,
        custom_origin_config: Optional[dict] = None,
        s3_origin_config: Optional[dict] = None,
    ) -> dict:
        """Update an existing origin's configuration.

        Args:
            distribution_id: Distribution ID.
            origin_id: Origin ID to update.
            domain_name: Origin server domain.
            origin_path: Optional path prefix.
            connection_attempts: Connection attempts (1-3).
            connection_timeout: Connection timeout (1-10).
            origin_shield_enabled: Enable Origin Shield.
            origin_shield_region: Region if shield enabled.
            custom_origin_config: Custom origin settings dict.
            s3_origin_config: S3 origin settings dict.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument, update_distribution errors.
        """
        dist = self._get_distribution(distribution_id)

        # Find the origin
        origin_idx = None
        for i, o in enumerate(dist.origins):
            if o.origin_id == origin_id:
                origin_idx = i
                break
        if origin_idx is None:
            raise ValueError(f"InvalidArgument: Origin with origin_id '{origin_id}' not found in distribution")

        # Validate origin_shield (G39, G40)
        if origin_shield_enabled:
            if not origin_shield_region:
                raise ValueError(
                    "InvalidArgument: Origin Shield is enabled but origin_shield_region is not specified"
                )
            if origin_shield_region not in VALID_AWS_REGIONS:
                raise ValueError(
                    f"InvalidArgument: origin_shield_region '{origin_shield_region}' is not a valid AWS region"
                )
        else:
            if origin_shield_region is not None:
                raise ValueError(
                    "InvalidArgument: Origin Shield is disabled but origin_shield_region is specified"
                )

        # Get config, update the origin
        config = self._config_dict_from_distribution(dist)
        updated_origin = config["origins"][origin_idx].copy()
        updated_origin["domain_name"] = domain_name
        updated_origin["origin_path"] = origin_path
        updated_origin["connection_attempts"] = connection_attempts
        updated_origin["connection_timeout"] = connection_timeout
        updated_origin["origin_shield_enabled"] = origin_shield_enabled
        updated_origin["origin_shield_region"] = origin_shield_region
        if custom_origin_config is not None:
            updated_origin["custom_origin_config"] = custom_origin_config
        if s3_origin_config is not None:
            updated_origin["s3_origin_config"] = s3_origin_config
        config["origins"][origin_idx] = updated_origin

        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def remove_origin(self, distribution_id: str, origin_id: str) -> dict:
        """Remove an origin from a distribution.

        Args:
            distribution_id: Distribution ID.
            origin_id: Origin ID to remove.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument (if referenced), update_distribution errors.
        """
        dist = self._get_distribution(distribution_id)

        # Check origin exists
        if not any(o.origin_id == origin_id for o in dist.origins):
            raise ValueError(f"InvalidArgument: Origin with origin_id '{origin_id}' not found in distribution")

        # Check references in cache behaviors (G20)
        all_cbs = [dist.default_cache_behavior] + dist.cache_behaviors if dist.default_cache_behavior else []
        for cb in all_cbs:
            if cb.target_origin_id == origin_id:
                raise ValueError(
                    f"InvalidArgument: Cannot remove origin '{origin_id}' because it is referenced "
                    f"by cache behavior with path_pattern='{cb.path_pattern}'"
                )

        # Check references in origin groups (G21)
        for og in dist.origin_groups:
            if og.primary_origin_id == origin_id or og.secondary_origin_id == origin_id:
                raise ValueError(
                    f"InvalidArgument: Cannot remove origin '{origin_id}' because it is referenced "
                    f"by origin group '{og.origin_group_name}'"
                )

        # Get config, remove origin, update
        config = self._config_dict_from_distribution(dist)
        config["origins"] = [o for o in config["origins"] if o["origin_id"] != origin_id]

        return self.update_distribution(distribution_id, dist.etag, config)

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
        trusted_key_groups: Optional[list] = None,
    ) -> dict:
        """Add a non-default cache behavior to a distribution.

        Args:
            distribution_id: Distribution ID.
            path_pattern: URL path pattern (not '*').
            target_origin_id: Origin ID to route to.
            viewer_protocol_policy: Protocol policy.
            allowed_methods: HTTP methods.
            cached_methods: Cached methods.
            compress: Enable compression.
            default_ttl: Default TTL (seconds).
            min_ttl: Min TTL (seconds).
            max_ttl: Max TTL (seconds).
            trusted_key_groups: Key groups for signed URLs.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument, TooManyCacheBehaviors.
        """
        dist = self._get_distribution(distribution_id)

        if path_pattern == "*":  # G22
            raise ValueError(
                "InvalidArgument: Path pattern '*' is reserved for the default cache behavior"
            )

        # Check count (G24)
        total_behaviors = 1 + len(dist.cache_behaviors) + 1  # default + existing + this one
        if total_behaviors > MAX_CACHE_BEHAVIORS:
            raise ValueError(
                f"TooManyCacheBehaviors: Maximum {MAX_CACHE_BEHAVIORS} cache behaviors per distribution"
            )

        # Validate target_origin_id (G23)
        origin_ids = {o.origin_id for o in dist.origins}
        if target_origin_id not in origin_ids:
            raise ValueError(
                f"InvalidArgument: target_origin_id '{target_origin_id}' does not match any origin"
            )

        # Validate TTLs (G41)
        self._validate_ttl_order(min_ttl, default_ttl, max_ttl)

        allowed_methods = allowed_methods or ["GET", "HEAD"]
        cached_methods = cached_methods or ["GET", "HEAD"]
        trusted_key_groups = trusted_key_groups or []

        # Build cache behavior data
        cb_data = {
            "path_pattern": path_pattern,
            "target_origin_id": target_origin_id,
            "viewer_protocol_policy": viewer_protocol_policy,
            "allowed_methods": allowed_methods,
            "cached_methods": cached_methods,
            "compress": compress,
            "default_ttl": default_ttl,
            "min_ttl": min_ttl,
            "max_ttl": max_ttl,
            "trusted_key_groups": trusted_key_groups,
        }

        config = self._config_dict_from_distribution(dist)
        config["cache_behaviors"].append(cb_data)

        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def update_cache_behavior(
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
        trusted_key_groups: Optional[list] = None,
    ) -> dict:
        """Update an existing non-default cache behavior identified by its path pattern.

        Args:
            distribution_id: Distribution ID.
            path_pattern: Path pattern of behavior to update.
            target_origin_id: Origin ID.
            viewer_protocol_policy: Protocol policy.
            allowed_methods: HTTP methods.
            cached_methods: Cached methods.
            compress: Enable compression.
            default_ttl: Default TTL (seconds).
            min_ttl: Min TTL (seconds).
            max_ttl: Max TTL (seconds).
            trusted_key_groups: Key groups for signed URLs.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument.
        """
        dist = self._get_distribution(distribution_id)

        # Find the cache behavior
        idx = None
        for i, cb in enumerate(dist.cache_behaviors):
            if cb.path_pattern == path_pattern:
                idx = i
                break
        if idx is None:
            raise ValueError(
                f"InvalidArgument: No cache behavior found with path_pattern '{path_pattern}'"
            )

        # Validate target_origin_id
        origin_ids = {o.origin_id for o in dist.origins}
        if target_origin_id not in origin_ids:
            raise ValueError(
                f"InvalidArgument: target_origin_id '{target_origin_id}' does not match any origin"
            )

        # Validate TTLs
        self._validate_ttl_order(min_ttl, default_ttl, max_ttl)

        allowed_methods = allowed_methods or ["GET", "HEAD"]
        cached_methods = cached_methods or ["GET", "HEAD"]
        trusted_key_groups = trusted_key_groups or []

        config = self._config_dict_from_distribution(dist)
        config["cache_behaviors"][idx] = {
            "path_pattern": path_pattern,
            "target_origin_id": target_origin_id,
            "viewer_protocol_policy": viewer_protocol_policy,
            "allowed_methods": allowed_methods,
            "cached_methods": cached_methods,
            "compress": compress,
            "default_ttl": default_ttl,
            "min_ttl": min_ttl,
            "max_ttl": max_ttl,
            "trusted_key_groups": trusted_key_groups,
        }

        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def remove_cache_behavior(self, distribution_id: str, path_pattern: str) -> dict:
        """Remove a non-default cache behavior.

        Args:
            distribution_id: Distribution ID.
            path_pattern: Path pattern of behavior to remove.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument.
        """
        dist = self._get_distribution(distribution_id)

        if path_pattern == "*":
            raise ValueError(
                "InvalidArgument: Cannot remove the default cache behavior"
            )

        # Find the cache behavior
        idx = None
        for i, cb in enumerate(dist.cache_behaviors):
            if cb.path_pattern == path_pattern:
                idx = i
                break
        if idx is None:
            raise ValueError(
                f"InvalidArgument: No cache behavior found with path_pattern '{path_pattern}'"
            )

        config = self._config_dict_from_distribution(dist)
        config["cache_behaviors"].pop(idx)

        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def add_origin_group(
        self,
        distribution_id: str,
        origin_group_name: str,
        primary_origin_id: str,
        secondary_origin_id: str,
        failover_status_codes: Optional[list] = None,
        selection_criteria: str = "default",
    ) -> dict:
        """Add an origin failover group.

        Args:
            distribution_id: Distribution ID.
            origin_group_name: Name for the group.
            primary_origin_id: Primary origin ID.
            secondary_origin_id: Failover origin ID.
            failover_status_codes: Status codes triggering failover.
            selection_criteria: Selection criteria.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument, TooManyOriginGroups.
        """
        dist = self._get_distribution(distribution_id)

        # Check max (G26)
        if len(dist.origin_groups) >= MAX_ORIGIN_GROUPS:
            raise ValueError(
                f"TooManyOriginGroups: Maximum {MAX_ORIGIN_GROUPS} origin groups per distribution"
            )

        # Validate (G25)
        if primary_origin_id == secondary_origin_id:
            raise ValueError(
                "InvalidArgument: primary_origin_id and secondary_origin_id must be different"
            )

        origin_ids = {o.origin_id for o in dist.origins}
        if primary_origin_id not in origin_ids:
            raise ValueError(
                f"InvalidArgument: primary_origin_id '{primary_origin_id}' does not reference an existing origin"
            )
        if secondary_origin_id not in origin_ids:
            raise ValueError(
                f"InvalidArgument: secondary_origin_id '{secondary_origin_id}' does not reference an existing origin"
            )

        failover_status_codes = failover_status_codes or [500, 502, 503, 504]
        valid_failover_codes = {400, 403, 404, 416, 500, 502, 503, 504}
        for code in failover_status_codes:
            if code not in valid_failover_codes:
                raise ValueError(
                    f"InvalidArgument: Invalid failover status code {code}"
                )

        og_data = {
            "origin_group_name": origin_group_name,
            "primary_origin_id": primary_origin_id,
            "secondary_origin_id": secondary_origin_id,
            "failover_status_codes": failover_status_codes,
            "selection_criteria": selection_criteria,
        }

        config = self._config_dict_from_distribution(dist)
        config["origin_groups"].append(og_data)

        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def remove_origin_group(self, distribution_id: str, origin_group_name: str) -> dict:
        """Remove an origin failover group by its name.

        Args:
            distribution_id: Distribution ID.
            origin_group_name: Name of the origin group to remove.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument.
        """
        dist = self._get_distribution(distribution_id)

        # Find the origin group
        idx = None
        for i, og in enumerate(dist.origin_groups):
            if og.origin_group_name == origin_group_name:
                idx = i
                break
        if idx is None:
            raise ValueError(
                f"InvalidArgument: No origin group found with name '{origin_group_name}'"
            )

        config = self._config_dict_from_distribution(dist)
        config["origin_groups"].pop(idx)

        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def configure_geo_restriction(self, distribution_id: str, restriction_type: str,
                                    locations: Optional[list] = None) -> dict:
        """Configure geo-restriction for a distribution.

        Args:
            distribution_id: Distribution ID.
            restriction_type: 'none', 'whitelist', or 'blacklist'.
            locations: List of 2-letter uppercase ISO country codes.

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument.
        """
        dist = self._get_distribution(distribution_id)
        locations = locations or []

        if restriction_type not in ("none", "whitelist", "blacklist"):
            raise ValueError(
                f"InvalidArgument: Invalid restriction_type '{restriction_type}'"
            )

        if restriction_type == "none" and locations:
            raise ValueError(
                "InvalidArgument: restriction_type is 'none' but locations are specified"
            )

        if restriction_type != "none":
            self._validate_country_codes(locations)  # G31

        config = self._config_dict_from_distribution(dist)
        config["geo_restriction"] = {
            "restriction_type": restriction_type,
            "locations": locations,
        }

        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def configure_custom_error_response(
        self,
        distribution_id: str,
        error_code: int,
        response_page_path: Optional[str] = None,
        response_code: Optional[str] = None,
        error_caching_min_ttl: int = 300,
    ) -> dict:
        """Add or update a custom error response for a distribution.

        Args:
            distribution_id: Distribution ID.
            error_code: HTTP error code to handle.
            response_page_path: Path to custom error page.
            response_code: HTTP code to return.
            error_caching_min_ttl: Min cache duration (seconds).

        Returns:
            Updated Distribution with new ETag.

        Raises:
            ValueError: NoSuchDistribution, InvalidArgument.
        """
        dist = self._get_distribution(distribution_id)

        if error_code not in VALID_ERROR_CODES:  # G32
            raise ValueError(
                f"InvalidArgument: Invalid error_code {error_code}; "
                f"must be one of {sorted(VALID_ERROR_CODES)}"
            )

        if response_page_path is not None and response_code is None:  # G33
            raise ValueError(
                "InvalidArgument: response_page_path is set but response_code is missing"
            )
        if response_code is not None and response_page_path is None:  # G34
            raise ValueError(
                "InvalidArgument: response_code is set but response_page_path is missing"
            )
        if response_page_path and not response_page_path.startswith("/"):
            raise ValueError(
                f"InvalidArgument: response_page_path '{response_page_path}' must start with '/'"
            )

        cer_data = {
            "error_code": error_code,
            "response_page_path": response_page_path,
            "response_code": response_code,
            "error_caching_min_ttl": error_caching_min_ttl,
        }

        config = self._config_dict_from_distribution(dist)

        # Update existing or add new
        found = False
        for i, cer in enumerate(config["custom_error_responses"]):
            if cer["error_code"] == error_code:
                config["custom_error_responses"][i] = cer_data
                found = True
                break
        if not found:
            config["custom_error_responses"].append(cer_data)

        return self.update_distribution(distribution_id, dist.etag, config)

    @tool
    def list_available_price_classes(self) -> dict:
        """Return the available price class options.

        Args: None

        Returns:
            Dict with 'price_classes' list.
        """
        return {
            "price_classes": ["PriceClass_100", "PriceClass_200", "PriceClass_All"]
        }

    @tool
    def get_distribution_status(self, distribution_id: str) -> dict:
        """Return just the status of a distribution.

        Args:
            distribution_id: Distribution ID.

        Returns:
            Dict with 'status' field.

        Raises:
            ValueError: NoSuchDistribution.
        """
        dist = self._get_distribution(distribution_id)
        return {"status": dist.status}


TOOL_CLASS = CloudFrontCDN
