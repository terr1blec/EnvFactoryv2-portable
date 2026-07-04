# CloudFrontCDN — Research Report

---

## 1. Existing-Environment Analysis

### Covered Domains and Systems

| Domain | Environment | What It Models |
|--------|-------------|----------------|
| **ip** | **DnsManager** | AWS Route 53: hosted zones, resource record sets (8 routing policies), health checks (7 types), DNSSEC (KSKs), CIDR collections for IP-based routing |
| **resource** | **CloudVM** | AWS EC2 + EBS: instances, block volumes, snapshots, images (AMIs), security groups, key pairs, across regions and zones |

### Coverage Gaps Identified

1. **Missing CDN / content delivery layer** — The gap *between* DNS and compute: once a domain resolves (DnsManager), traffic reaches servers (CloudVM). But no environment models the CDN that sits between them — content delivery networks are a core piece of real-world cloud infrastructure. CloudFront is the AWS-native CDN that integrates with both Route 53 (CNAME/ALIAS records pointing to distributions) and EC2/S3 (origins pointing to instances or buckets).

2. **Missing security / certificate layer** — AWS Certificate Manager (ACM) for SSL/TLS certificate lifecycle, closely tied to both Route 53 (DNS validation) and CloudFront (viewer certificates).

3. **Missing load balancing layer** — Elastic Load Balancing (ALB/NLB) that routes traffic to CloudVM instances, with complex listener rules, target groups, and health checks.

4. **Domain coverage is thin** — Only 2 of 17 available domains (ip, resource) have environments. No coverage in finance, social_media, academic, legal, health, business, security, code, energy, environment, agriculture, travel, film, or gaming.

---

## 2. Proposed Research Directions

### Direction A: CloudFrontCDN (committed — see below)
**Domain:** resource  
**What:** AWS CloudFront content delivery network — the CDN layer. Users create distributions, configure origins (custom HTTP/S or S3), set up path-based cache behaviors, geo-restrict content, configure custom error pages, attach SSL certificates, and invalidate cached objects.

### Direction B: PaymentProcessor
**Domain:** finance  
**What:** A Stripe-like payment processing system. Users manage customers, payment methods, PaymentIntents (state machine: requires_payment_method → processing → succeeded/failed), charges, refunds, disputes, connected accounts. Rich lifecycle with complex failure modes, idempotency, and balance transactions.

### Direction C: CertificateManager
**Domain:** security  
**What:** AWS ACM for SSL/TLS certificate lifecycle (requested → pending_validation → issued → expired → failed). Users request certificates, choose validation method (DNS/email), manage renewals, and deploy to CloudFront or CloudVM. Directly connects to DnsManager (DNS validation requires CNAME records in hosted zones).

### Commitment: CloudFrontCDN

**Why CloudFrontCDN wins:**

- **Bridges two existing environments** — DnsManager users can point custom domains (CNAMEs) at CloudFront distributions; CloudVM users can set their instances as origins. This creates a three-tier architecture pattern: DNS → CDN → Compute/Storage.
- **The richest API surface** — CloudFront has ~30 API operations and deeply nested data types with complex interdependencies (origins → cache behaviors → origin groups → geo-restrictions → viewer certificates → invalidations). Far more interesting than ACM's relatively flat API.
- **Realistic state machine** — Distributions transition through `InProgress` → `Deployed` with ETag-based concurrency control. Invalidations transition `InProgress` → `Completed`. Origin groups have failover criteria.
- **Natural constraint density** — The real AWS API has dozens of limits (500 distributions/account, 100 origins/distribution, 75 cache behaviors, 100 CNAMEs, 10 origin groups, 150 paths/second for invalidation) that create realistic planning puzzles.
- **Edge services integration** — Optional WAF (WebACLId), Lambda@Edge, CloudFront Functions, real-time logs, response headers policies — all create additional dependency chains.

---

## 3. Overview

CloudFrontCDN models the AWS CloudFront content delivery network. The core resource is a **Distribution** — a globally distributed edge cache configuration that tells CloudFront where content lives (origins), how to cache it (cache behaviors), who can access it (geo-restrictions, signed URLs), and how to handle errors (custom error responses).

**Core resources and their relationships:**

```
Distribution
├── Origin(s) [1-100] — where content is stored (HTTP servers, S3 buckets, VPC origins)
│   └── OriginGroup(s) [0-10] — primary+secondary failover pairs referencing origins
├── DefaultCacheBehavior (required) — catch-all routing for requests
│   └── CacheBehavior(s) [0-75] — path-pattern-based routing
│       └── ViewerProtocolPolicy, AllowedMethods, TTL settings, TrustedKeyGroups
├── ViewerCertificate — SSL/TLS config (CloudFront default cert, ACM, or IAM)
├── GeoRestriction — whitelist/blacklist of countries
├── CustomErrorResponse(s) — custom error pages for 4xx/5xx
├── WebACLId — optional WAF association
└── Invalidation(s) — cache invalidation requests (one-time operation)
```

---

## 4. Research Findings

### 4.1 Distribution Lifecycle

- **Status field**: `InProgress` (propagating to edge locations) → `Deployed` (fully propagated). Transitions happen asynchronously after Create/Update.
- **ETag-based concurrency**: Every GetDistribution/GetDistributionConfig response includes an `ETag` header. UpdateDistribution and DeleteDistribution require the latest `ETag` via `If-Match`. Using a stale ETag returns `InvalidIfMatchVersion`.
- **Disable-before-delete**: A distribution must be disabled (`Enabled=false`) before it can be deleted. Attempting to delete an enabled distribution returns `DistributionNotDisabled`.

### 4.2 Origins

- **Origin types**: `CustomOriginConfig` (HTTP/HTTPS servers including ALB, EC2, S3 static website), `S3OriginConfig` (S3 bucket without static website hosting), `VpcOriginConfig` (VPC origin).
- **Required**: `DomainName` (e.g., `myorigin.example.com` or `mybucket.s3.amazonaws.com`) and `Id` (unique string within the distribution).
- **Connection settings**: `ConnectionAttempts` (1-3, default 3), `ConnectionTimeout` (1-10s, default 10s), `OriginReadTimeout` (1-120s, default 30s), `OriginKeepaliveTimeout` (1-300s, default 5s for custom origins).
- **Origin Shield**: Optional regional caching layer; requires `Enabled` flag and `OriginShieldRegion`.

### 4.3 Cache Behaviors

- **DefaultCacheBehavior** is required; its path pattern is always `*`.
- **CacheBehavior(s)** are optional, ordered list; CloudFront evaluates path patterns in order, first match wins.
- **Required fields**: `PathPattern` (e.g., `/images/*.jpg`), `TargetOriginId` (must match an origin's `Id`), `ViewerProtocolPolicy` (`allow-all`, `https-only`, `redirect-to-https`).
- **TTL**: When using deprecated ForwardedValues, MinTTL/MaxTTL/DefaultTTL apply. Modern approach uses CachePolicyId/OringinRequestPolicyId.
- **AllowedMethods**: Can restrict to GET/HEAD, add OPTIONS, or allow all (GET, HEAD, OPTIONS, PUT, PATCH, POST, DELETE).
- **TrustedKeyGroups**: When set, the cache behavior requires signed URLs or cookies for all matching requests.

### 4.4 Geo-Restriction

- `RestrictionType`: `none`, `whitelist`, or `blacklist`.
- `Items`: 2-letter uppercase ISO 3166-1 alpha-2 country codes (e.g., "US", "CN", "RU").
- Works via MaxMind GeoIP databases.

### 4.5 Custom Error Responses

- Keyed by `ErrorCode` (HTTP status code in 4xx or 5xx range).
- Optional: `ResponsePagePath` (custom error page), `ResponseCode` (status to return), `ErrorCachingMinTTL` (min seconds to cache the error).

### 4.6 Viewer Certificate

- Three mutually exclusive options: `CloudFrontDefaultCertificate=true` (for CloudFront domain only), `ACMCertificateArn` (ACM cert, must be in us-east-1), `IAMCertificateId` (IAM server cert).
- If using aliases/CNAMEs, must specify either ACM or IAM cert plus `MinimumProtocolVersion` and `SSLSupportMethod`.
- `SSLSupportMethod`: `sni-only` (recommended), `vip` (dedicated IP, extra charge), `static-ip` (special case).
- `MinimumProtocolVersion`: values from `SSLv3` through `TLSv1.2_2025`.

### 4.7 Invalidations

- One-time operation to remove cached objects at edge locations.
- `Paths`: list of path strings (e.g., `/images/*`, `/index.html`), max 150 paths per second.
- `CallerReference`: unique idempotency token. Reusing a CallerReference with same paths returns the existing invalidation; reusing with different paths returns `InvalidationBatchAlreadyExists`.
- Status transitions: `InProgress` → `Completed`.

### 4.8 Key Limits (from real AWS quotas)

| Limit | Value |
|-------|-------|
| Distributions per account | 500 |
| Origins per distribution | 100 |
| Cache behaviors per distribution | 75 |
| Origin groups per distribution | 10 |
| Alternate domain names (CNAMEs) per distribution | 100 |
| SSL certificates per account (dedicated IP) | 2 |
| Invalidations (paths per second) | 150 |
| Wildcard invalidations per second | 1 |
| Custom cache policies per account | 20 |
| Staging distributions per account | 20 |

### 4.9 Error Codes

- `DistributionAlreadyExists` (409): CallerReference reused with different config.
- `InvalidArgument` (400): Malformed parameter.
- `DistributionNotDisabled` (409): Attempted delete while distribution enabled.
- `InvalidIfMatchVersion` (400): Stale ETag.
- `TooManyDistributions` (409): Account distribution limit reached.
- `NoSuchDistribution` (404): Distribution ID not found.
- `CNAMEAlreadyExists` (409): CNAME already in use by another distribution.
- `PreconditionFailed` (412): if-match condition failed.
- `InvalidViewerCertificate` (400): Certificate mismatch or wrong region.

---

## 5. Entities

### 5.1 Distribution
The primary resource. A globally distributed content delivery configuration.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `distribution_id` | string | Auto-generated, format `E[0-9A-Z]{13}` | - | Unique identifier |
| `arn` | string | Auto-generated | - | ARN, e.g. `arn:aws:cloudfront::123456789012:distribution/E1U5RQF7T870K0` |
| `caller_reference` | string | 1-128 chars, unique per account | - | Idempotency token |
| `domain_name` | string | Auto-generated | - | CloudFront domain, e.g. `d111111abcdef8.cloudfront.net` |
| `status` | string | `InProgress`, `Deployed` | - | Deployment status |
| `enabled` | boolean | - | - | Whether distribution is enabled |
| `comment` | string | Max 128 chars | `""` | Description |
| `default_root_object` | string | Must not start with `/`, max length | `""` | Default object for root URL, e.g. `index.html` |
| `http_version` | string | `http1.1`, `http2`, `http3`, `http2and3` | `http2` | HTTP versions supported |
| `is_ipv6_enabled` | boolean | - | `true` | Whether to respond to IPv6 DNS requests |
| `price_class` | string | `PriceClass_100`, `PriceClass_200`, `PriceClass_All` | `PriceClass_All` | Price class determining edge locations |
| `web_acl_id` | string | Optional | `null` | WAF web ACL identifier/ARN |
| `etag` | string | Auto-generated | - | Version identifier for concurrency |
| `in_progress_invalidation_batches` | integer | Auto-generated, >= 0 | 0 | Count of ongoing invalidations |
| `last_modified_time` | string | ISO 8601 | - | Last modification timestamp |
| `created_at` | string | ISO 8601 | - | Creation timestamp |

### 5.2 Origin
A content source for the distribution.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `origin_id` | string | 1-64 chars, unique within distribution | - | Logical identifier referenced by cache behaviors |
| `distribution_id` | string | FK to Distribution | - | Parent distribution |
| `domain_name` | string | Valid domain name or S3 endpoint | - | Origin server domain name |
| `origin_path` | string | Optional, must start with `/` if set | `""` | Path appended to origin domain |
| `connection_attempts` | integer | 1-3 | 3 | Number of connection attempts |
| `connection_timeout` | integer | 1-10 seconds | 10 | Connection timeout (seconds) |
| `origin_shield_enabled` | boolean | - | `false` | Whether Origin Shield is enabled |
| `origin_shield_region` | string | Valid AWS region code | `null` | Region for Origin Shield (required if shield enabled) |
| `custom_origin_config` | dict | See nested fields | `null` | Custom origin settings (HTTP port, HTTPS port, protocol policy, etc.) |
| `custom_origin_config.http_port` | integer | 1-65535 | 80 | HTTP port for custom origin |
| `custom_origin_config.https_port` | integer | 1-65535 | 443 | HTTPS port for custom origin |
| `custom_origin_config.origin_protocol_policy` | string | `http-only`, `match-viewer`, `https-only` | `match-viewer` | Protocol for connecting to origin |
| `custom_origin_config.origin_read_timeout` | integer | 1-120 | 30 | Origin read timeout (seconds) |
| `custom_origin_config.origin_keepalive_timeout` | integer | 1-300 | 5 | Keep-alive timeout (seconds) |
| `custom_origin_config.ip_address_type` | string | `ipv4`, `ipv6`, `dualstack` | `ipv4` | IP protocol for origin connection |
| `custom_origin_config.origin_ssl_protocols` | list[string] | `SSLv3`, `TLSv1`, `TLSv1.1`, `TLSv1.2` | `["TLSv1.2"]` | Allowed SSL protocols |
| `s3_origin_config` | dict | See nested fields | `null` | S3 origin settings |
| `s3_origin_config.origin_access_identity` | string | Optional | `null` | OAI for S3 bucket access |
| `created_at` | string | ISO 8601 | - | Creation timestamp |

### 5.3 CacheBehavior
Controls how requests matching a path pattern are handled.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `cache_behavior_id` | string | Auto-generated | - | Unique identifier |
| `distribution_id` | string | FK to Distribution | - | Parent distribution |
| `path_pattern` | string | Must not be `*` for non-default; max length | - | URL path pattern (e.g. `/images/*`) |
| `target_origin_id` | string | Must match an Origin.origin_id in this distribution | - | Origin to route matching requests to |
| `viewer_protocol_policy` | string | `allow-all`, `https-only`, `redirect-to-https` | `redirect-to-https` | Protocol viewers must use |
| `allowed_methods` | list[string] | Subset of `["GET","HEAD","OPTIONS","PUT","PATCH","POST","DELETE"]` | `["GET","HEAD"]` | HTTP methods to forward |
| `cached_methods` | list[string] | Subset of allowed_methods | `["GET","HEAD"]` | Methods that can be cached |
| `compress` | boolean | - | `false` | Enable automatic compression |
| `default_ttl` | integer | 0-31536000 | 86400 | Default TTL (seconds) when no origin Cache-Control |
| `min_ttl` | integer | 0-31536000 | 0 | Minimum TTL (seconds) |
| `max_ttl` | integer | 0-31536000 | 31536000 | Maximum TTL (seconds) |
| `smooth_streaming` | boolean | - | `false` | Enable Smooth Streaming |
| `field_level_encryption_id` | string | Optional | `null` | Field-level encryption config ID |
| `response_headers_policy_id` | string | Optional | `null` | Response headers policy ID |
| `trusted_key_groups` | list[string] | Max 4 groups | `[]` | Key groups for signed URL verification |
| `is_default` | boolean | Exactly one per distribution | false | Whether this is the default cache behavior |

### 5.4 OriginGroup
A failover group containing a primary and secondary origin.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `origin_group_id` | string | Auto-generated | - | Unique identifier |
| `distribution_id` | string | FK to Distribution | - | Parent distribution |
| `origin_group_name` | string | 1-64 chars, unique within distribution | - | Logical name |
| `primary_origin_id` | string | Must reference an Origin.origin_id in this distribution | - | Primary origin |
| `secondary_origin_id` | string | Must reference an Origin.origin_id, different from primary | - | Failover origin |
| `failover_status_codes` | list[integer] | HTTP codes: 400, 403, 404, 416, 500, 502, 503, 504 | `[500, 502, 503, 504]` | Status codes triggering failover |
| `selection_criteria` | string | `default`, `media-quality-based` | `default` | How origins are selected |

### 5.5 ViewerCertificate
SSL/TLS configuration for viewer connections.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `distribution_id` | string | FK to Distribution | - | Parent distribution |
| `certificate_source` | string | `cloudfront`, `acm`, `iam` | `cloudfront` | Where the certificate comes from |
| `acm_certificate_arn` | string | If source=acm, must be us-east-1 ARN | `null` | ACM certificate ARN |
| `iam_certificate_id` | string | If source=iam, max 32 chars | `null` | IAM certificate ID |
| `cloudfront_default_certificate` | boolean | Only valid if source=cloudfront | `true` | Use CloudFront default cert |
| `ssl_support_method` | string | `sni-only`, `vip`, `static-ip` | `sni-only` | How clients connect via HTTPS |
| `minimum_protocol_version` | string | See valid values below | `TLSv1.2_2021` | Minimum SSL/TLS version |
| `certificate` | string | Deprecated | `null` | Legacy certificate field |

Valid `minimum_protocol_version` values: `SSLv3`, `TLSv1`, `TLSv1_2016`, `TLSv1.1_2016`, `TLSv1.2_2018`, `TLSv1.2_2019`, `TLSv1.2_2021`, `TLSv1.2_2025`, `TLSv1.3_2025`.

### 5.6 GeoRestriction
Country-level access controls.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `distribution_id` | string | FK to Distribution | - | Parent distribution |
| `restriction_type` | string | `none`, `whitelist`, `blacklist` | `none` | Type of geo restriction |
| `locations` | list[string] | ISO 3166-1 alpha-2, uppercase | `[]` | Country codes to whitelist or blacklist |

### 5.7 CustomErrorResponse
Custom error page configuration for HTTP errors.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `error_code` | integer | 400, 403, 404, 405, 414, 416, 500, 502, 503, 504 | - | HTTP status code to handle |
| `response_page_path` | string | Must start with `/`, max 100KB path | `null` | Path to custom error page |
| `response_code` | string | 200, 400, 403, 404, 500 | `null` | HTTP code to return to viewer |
| `error_caching_min_ttl` | integer | 0-31536000 | 300 | Min seconds to cache error responses |

### 5.8 Alias (CNAME)
An alternate domain name for the distribution.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `distribution_id` | string | FK to Distribution | - | Parent distribution |
| `cname` | string | Valid domain name, max 255 chars, no wildcards unless at apex | - | Alternate domain name (e.g. `www.example.com`) |

### 5.9 Invalidation
A request to remove cached objects from edge locations.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `invalidation_id` | string | Auto-generated, format `IDFDVBD632BHDS5` | - | Unique identifier |
| `distribution_id` | string | FK to Distribution | - | Parent distribution |
| `caller_reference` | string | 1-128 chars, unique per invalidation | - | Idempotency token |
| `paths` | list[string] | Max 150 items; each path <= 8192 bytes | - | Object paths to invalidate |
| `status` | string | `InProgress`, `Completed` | - | Processing status |
| `create_time` | string | ISO 8601 | - | Creation timestamp |

---

## 6. Tools

### 6.1 create_distribution
Creates a new CloudFront distribution.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `caller_reference` | string | *required* | Unique idempotency token (1-128 chars) |
| `comment` | string | `""` | Description (max 128 chars) |
| `enabled` | boolean | *required* | Enable/disable the distribution |
| `default_root_object` | string | `""` | Default object for root URL |
| `http_version` | string | `http2` | HTTP versions to support |
| `is_ipv6_enabled` | boolean | `true` | IPv6 support |
| `price_class` | string | `PriceClass_All` | Price class |
| `web_acl_id` | string | `null` | WAF web ACL |
| `origins` | list[dict] | *required* | List of origin configs (at least 1) |
| `default_cache_behavior` | dict | *required* | Default cache behavior config |
| `cache_behaviors` | list[dict] | `[]` | Additional cache behaviors |
| `origin_groups` | list[dict] | `[]` | Origin failover groups |
| `viewer_certificate` | dict | *derived* | SSL/TLS cert config (default cert if no aliases) |
| `aliases` | list[string] | `[]` | Alternate domain names (CNAMEs) |
| `geo_restriction` | dict | `{"type":"none","locations":[]}` | Geo restriction config |
| `custom_error_responses` | list[dict] | `[]` | Custom error page configs |

**Behavior:**
- Validates caller_reference uniqueness (reuse with different config → `DistributionAlreadyExists`)
- Validates origins: at least 1, max 100; each must have unique ID; domain names must be valid
- Validates default_cache_behavior: `target_origin_id` must match an origin's ID
- Validates aliases: no duplicates, no CNAME conflicts across distributions
- Auto-generates `distribution_id` (E followed by 13 alphanumeric characters) and `domain_name` (`.cloudfront.net`)
- Sets initial status to `InProgress`, generates ETag
- Enforces account limit (max 500 distributions → `TooManyDistributions`)
- Auto-assigns the CloudFront default certificate if no aliases are specified
- If aliases are specified but no viewer_certificate is provided, fails with `InvalidViewerCertificate`

**Returns:** The created `Distribution` object with ETag.

**Errors:** `DistributionAlreadyExists`, `InvalidArgument`, `TooManyDistributions`, `InvalidViewerCertificate`, `CNAMEAlreadyExists`, `TooManyOrigins`, `TooManyCacheBehaviors`

### 6.2 get_distribution
Retrieves a distribution's full details.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |

**Returns:** Distribution object + ETag header (embedded in response).

**Errors:** `NoSuchDistribution`

### 6.3 get_distribution_config
Retrieves a distribution's configuration (without distribution-level read-only fields).

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |

**Returns:** DistributionConfig + ETag.

**Errors:** `NoSuchDistribution`

### 6.4 update_distribution
Updates a distribution's configuration. Requires the latest ETag.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `if_match` | string | *required* | Current ETag from get_distribution |
| `distribution_config` | dict | *required* | Full updated DistributionConfig |

**Behavior:**
- `IfMatch` must match the latest ETag; stale ETag → `InvalidIfMatchVersion` or `PreconditionFailed`
- Re-validates all config (same rules as create)
- Status transitions to `InProgress` after update
- Generates new ETag on success
- Cannot change the distribution ID or domain name
- If disabling the distribution, sets `enabled=false`; this is a prerequisite for deletion

**Returns:** Updated Distribution with new ETag.

**Errors:** `NoSuchDistribution`, `InvalidIfMatchVersion`, `InvalidArgument`, `TooManyOrigins`, `TooManyCacheBehaviors`, `CNAMEAlreadyExists`, `InvalidViewerCertificate`

### 6.5 delete_distribution
Deletes a disabled distribution.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `if_match` | string | *required* | Current ETag |

**Behavior:**
- Distribution must be `enabled=false` → `DistributionNotDisabled` if still enabled
- ETag must match → `InvalidIfMatchVersion` if stale
- Fully removes the distribution and its associated resources

**Errors:** `NoSuchDistribution`, `DistributionNotDisabled`, `InvalidIfMatchVersion`

### 6.6 enable_distribution
Enables a disabled distribution (shorthand for update_distribution with `enabled=true`).

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |

**Behavior:** Convenience shortcut that fetches current config, sets `enabled=true`, and calls update_distribution.

### 6.7 disable_distribution
Disables a distribution (shorthand for update_distribution with `enabled=false`).

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |

**Behavior:** Convenience shortcut; prerequisite for deletion.

### 6.8 list_distributions
Lists all distributions with optional pagination.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `max_items` | integer | 20 | Max items to return (1-100) |
| `marker` | string | `null` | Pagination marker from previous response |

**Returns:** List of Distribution summaries + pagination marker.

### 6.9 create_invalidation
Creates a cache invalidation request to remove cached objects.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `caller_reference` | string | *required* | Unique idempotency token |
| `paths` | list[string] | *required* | Paths to invalidate (max 150, or 1 wildcard) |

**Behavior:**
- Validates caller_reference: reuse with same paths → returns existing Invalidation; reuse with different paths → `InvalidationBatchAlreadyExists`
- Validates path format: each path must start with `/`
- Wildcard (`*`) paths limited to 1 per second; non-wildcard paths limited to total 150/sec
- Status initializes as `InProgress`, transitions to `Completed` (async)
- Increments distribution's `in_progress_invalidation_batches` count

**Returns:** Invalidation object.

**Errors:** `NoSuchDistribution`, `InvalidArgument`, `InvalidationBatchAlreadyExists`, `TooManyInvalidationsInProgress`

### 6.10 get_invalidation
Retrieves an invalidation's status.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `invalidation_id` | string | *required* | Invalidation ID |

**Returns:** Invalidation object with current status.

**Errors:** `NoSuchDistribution`, `NoSuchInvalidation`

### 6.11 list_invalidations
Lists invalidations for a distribution.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `max_items` | integer | 20 | Max items (1-100) |
| `marker` | string | `null` | Pagination marker |

**Returns:** List of Invalidation summaries.

**Errors:** `NoSuchDistribution`

### 6.12 add_origin
Adds an origin to an existing distribution.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `domain_name` | string | *required* | Origin server domain |
| `origin_id` | string | *required* | Unique origin ID for this distribution |
| `origin_path` | string | `""` | Optional path prefix |
| `connection_attempts` | integer | 3 | Connection attempts (1-3) |
| `connection_timeout` | integer | 10 | Connection timeout seconds (1-10) |
| `origin_shield_enabled` | boolean | `false` | Enable Origin Shield |
| `origin_shield_region` | string | `null` | Shield region (required if shield enabled) |
| `custom_origin_config` | dict | `null` | Custom origin settings (if HTTP/S origin) |
| `s3_origin_config` | dict | `null` | S3 origin settings (if S3 origin) |

**Behavior:** Validates origin ID uniqueness within distribution, then calls update_distribution with the added origin.

### 6.13 update_origin
Updates an origin's configuration.

**Parameters:** Same as add_origin, with `origin_id` identifying which to update.

### 6.14 remove_origin
Removes an origin from a distribution.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `origin_id` | string | *required* | Origin to remove |

**Behavior:** Fails if the origin is referenced by any cache behavior's `target_origin_id` or any origin group member.

### 6.15 add_cache_behavior
Adds a non-default cache behavior.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `path_pattern` | string | *required* | URL pattern (e.g. `/api/*`) |
| `target_origin_id` | string | *required* | Origin ID to route to |
| `viewer_protocol_policy` | string | `redirect-to-https` | Protocol policy |
| `allowed_methods` | list[string] | `["GET","HEAD"]` | HTTP methods |
| `cached_methods` | list[string] | `["GET","HEAD"]` | Cached methods |
| `compress` | boolean | `false` | Enable compression |
| `default_ttl` | integer | 86400 | Default TTL (seconds) |
| `min_ttl` | integer | 0 | Min TTL |
| `max_ttl` | integer | 31536000 | Max TTL |
| `trusted_key_groups` | list[string] | `[]` | Key groups for signed URLs |

**Behavior:** Adds to the cache behaviors list (at position after the default). Path patterns are evaluated in listed order. Fails if more than 75 total cache behaviors.

### 6.16 update_cache_behavior
Updates a cache behavior identified by its path pattern.

**Parameters:** Same fields as add_cache_behavior.

### 6.17 remove_cache_behavior
Removes a non-default cache behavior.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `path_pattern` | string | *required* | Path pattern of behavior to remove |

### 6.18 add_origin_group
Adds an origin failover group.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `origin_group_name` | string | *required* | Name for the group |
| `primary_origin_id` | string | *required* | Primary origin ID |
| `secondary_origin_id` | string | *required* | Failover origin ID |
| `failover_status_codes` | list[integer] | `[500,502,503,504]` | Status codes triggering failover |
| `selection_criteria` | string | `default` | Selection criteria |

**Behavior:** Both origins must exist in the distribution and be different from each other. Max 10 origin groups per distribution.

### 6.19 configure_geo_restriction
Configures geo-restriction for a distribution.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `restriction_type` | string | *required* | `none`, `whitelist`, `blacklist` |
| `locations` | list[string] | `[]` | 2-letter ISO country codes |

### 6.20 configure_custom_error_response
Adds or updates a custom error response for a distribution.

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |
| `error_code` | integer | *required* | HTTP error code |
| `response_page_path` | string | `null` | Custom error page path |
| `response_code` | string | `null` | HTTP code to return |
| `error_caching_min_ttl` | integer | 300 | Min cache duration (seconds) |

**Behavior:** `error_code` must be one of: 400, 403, 404, 405, 414, 416, 500, 502, 503, 504. If `response_page_path` is set, `response_code` is required. If `response_code` is set, `response_page_path` is required.

### 6.21 list_available_price_classes
Returns the available price class options.

**Parameters:** None.

**Returns:** `["PriceClass_100", "PriceClass_200", "PriceClass_All"]`

**Description:** PriceClass_100 = US, Canada, Europe; PriceClass_200 = PriceClass_100 + South Africa, Middle East, Singapore, Japan, etc.; PriceClass_All = all edge locations globally.

### 6.22 get_distribution_status
Returns just the status of a distribution (InProgress or Deployed).

**Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `distribution_id` | string | *required* | Distribution ID |

**Returns:** Status string.

**Errors:** `NoSuchDistribution`

---

## 7. Complexity Design

### Resource Lifecycles and State Machines

**Distribution state machine:**
```
[Create] → Status: InProgress → [Async propagation] → Status: Deployed
                ↓
[Update] → Status: InProgress → [Async propagation] → Status: Deployed
                ↓
[Disable] → Status: InProgress → [Propagation] → Status: Deployed (disabled)
                ↓
[Delete] (only when enabled=false) → Removed
```

**Invalidation state machine:**
```
[CreateInvalidation] → Status: InProgress → [Async] → Status: Completed
```

**ETag lifecycle:**
```
CreateDistribution → ETag=v1
UpdateDistribution (with If-Match: v1) → ETag=v2
UpdateDistribution (with If-Match: v1, but current is v2) → InvalidIfMatchVersion
```

---

### Rules (condition → outcome policies)

**R1 — CNAME exclusivity rule:** An alternate domain name (CNAME) can be associated with at most one CloudFront distribution across the entire account. Trying to add `www.example.com` as an alias to a second distribution when it's already attached to another distribution fails with `CNAMEAlreadyExists`.

**R2 — Disable-before-delete rule:** A distribution must be disabled (`enabled=false` and the change must have propagated to `Deployed` status) before it can be deleted. Attempting to delete a distribution whose `enabled=true` fails with `DistributionNotDisabled`. This means a user must first disable, wait for deployment, then delete.

**R3 — ETag concurrency rule:** Every update or delete requires the current ETag. If another user or process has modified the distribution since the ETag was fetched, the operation fails. This prevents lost updates — a user cannot accidentally overwrite someone else's changes.

**R4 — Origin reference integrity rule:** An origin cannot be removed from a distribution if any cache behavior's `target_origin_id` references it, or if any origin group lists it as a primary or secondary member. The user must first update or remove all referencing cache behaviors and origin groups.

**R5 — Default cache behavior rule:** Every distribution must have exactly one default cache behavior. Its path pattern is always `*` and cannot be modified. The default cache behavior's `target_origin_id` must always reference an existing origin.

**R6 — Cache behavior ordering rule:** Cache behaviors are evaluated in the order they appear in the list. The first matching `path_pattern` wins. Changing the order can completely change routing behavior. Users must be aware that inserting behaviors shifts evaluation priority.

**R7 — SSL certificate region rule:** If using an ACM certificate (via `ACMCertificateArn`), the certificate must be in the `us-east-1` region. Certificates from other regions cause `InvalidViewerCertificate`.

**R8 — Alias-SSL coupling rule:** If a distribution has any aliases (CNAMEs), it cannot use the CloudFront default certificate. The user must provide an ACM or IAM certificate, plus specify `minimum_protocol_version` and `ssl_support_method`. Distributions without aliases can use the default certificate.

**R9 — Origin Shield region rule:** If Origin Shield is enabled (`origin_shield_enabled=true`), the `origin_shield_region` must be specified and must be a valid AWS region close to the origin. If disabled, `origin_shield_region` must be null.

**R10 — Invalidation idempotency rule:** Reusing a `caller_reference` for an invalidation with the exact same paths returns the existing Invalidation object (idempotent). Reusing the same `caller_reference` with *different* paths fails with `InvalidationBatchAlreadyExists` — the user must use a new caller reference.

**R11 — Wildcard invalidation rate rule:** Wildcard invalidations (paths containing `*`) are limited to 1 per second. Non-wildcard paths are limited to 150 total per second. Exceeding these rates results in `TooManyInvalidationsInProgress` or throttling.

**R12 — Price class changes require re-deployment rule:** Changing a distribution's `price_class` triggers a full re-deployment. The distribution's status goes back to `InProgress` while CloudFront adds or removes edge locations.

---

### Dependencies (cross-entity checks an operation must pass before it succeeds)

**D1 — Cache behavior depends on origin:** A cache behavior's `target_origin_id` must reference an origin that exists in the same distribution. Creating a cache behavior that references a non-existent origin ID fails with `InvalidArgument`.

**D2 — Origin group depends on origins:** An origin group's `primary_origin_id` and `secondary_origin_id` must both reference existing origins in the same distribution, and they must be different from each other. Creating an origin group with identical primary and secondary origins fails.

**D3 — Distribution depends on viewer certificate / aliases:** If aliases are specified, a viewer certificate with matching coverage must also be specified. If no aliases are specified, the CloudFront default certificate is used automatically.

**D4 — Custom error response depends on origin for error pages:** If a custom error response specifies a `response_page_path`, the path must be routeable via at least one cache behavior in the distribution (i.e., there must be a cache behavior whose path pattern matches the error page path, targeting an origin that serves the error page content).

**D5 — Key group dependency:** If a cache behavior references `trusted_key_groups`, the key groups must exist. While key groups are outside the scope of this environment (modeled as string identifiers), the validation checks that referenced IDs are known.

**D6 — Stale ETag dependency chain:** The `update_distribution` and `delete_distribution` tools must receive a fresh ETag. Any intervening modification (by any tool) invalidates the ETag. This means users must follow a `get_distribution → modify → update with ETag` sequence.

**D7 — In-progress invalidation limit:** If the distribution's `in_progress_invalidation_batches` count reaches an internal limit (e.g., concurrent invalidation cap), creating more invalidations fails until some complete.

---

### Constraints (field-level or structural limits tighter than the real API)

**C1 — Distribution count ceiling:** Maximum 500 distributions per account (the real AWS limit). Attempting to create a 501st distribution fails with `TooManyDistributions`.

**C2 — Origin count per distribution:** Maximum 100 origins per distribution. Attempting to add a 101st origin fails with `TooManyOrigins`.

**C3 — Cache behavior count:** Maximum 75 cache behaviors (including the default) per distribution. Attempting to add a 76th fails with `TooManyCacheBehaviors`.

**C4 — Origin group count:** Maximum 10 origin groups per distribution.

**C5 — Alias (CNAME) count:** Maximum 100 alternate domain names per distribution.

**C6 — Invalidation path count:** Maximum 150 paths per invalidation request. Paths must each start with `/`. Maximum URL length per path is 8,192 bytes.

**C7 — Comment length:** Maximum 128 characters for the distribution comment.

**C8 — Connection settings range:** `connection_attempts`: 1-3. `connection_timeout`: 1-10 seconds. `origin_read_timeout`: 1-120 seconds. `origin_keepalive_timeout`: 1-300 seconds.

**C9 — TTL constraints:** `min_ttl` must be ≤ `default_ttl` must be ≤ `max_ttl`. All TTLs must be between 0 and 31,536,000 seconds (365 days).

**C10 — Caller reference uniqueness:** Each `caller_reference` value can only be used once for create_distribution. Reuse with different parameters returns `DistributionAlreadyExists`. Reuse with identical parameters returns the existing distribution (idempotent).

**C11 — Dedicated IP certificate limit:** Maximum 2 SSL certificates per account when using `SSLSupportMethod=vip` (dedicated IP). Using `sni-only` has no certificate count limit.

**C12 — Origin group failover codes constraint:** Only HTTP status codes in the set {400, 403, 404, 416, 500, 502, 503, 504} can be specified as failover criteria.

**C13 — Valid error codes for custom error responses:** Only 400, 403, 404, 405, 414, 416, 500, 502, 503, 504 are valid error codes.

---

## 8. Reference Data

### 8.1 ISO Country Codes (for geo-restriction)

| Code | Country |
|------|---------|
| US | United States |
| CA | Canada |
| GB | United Kingdom |
| DE | Germany |
| FR | France |
| JP | Japan |
| AU | Australia |
| IN | India |
| BR | Brazil |
| CN | China |
| RU | Russia |
| AE | United Arab Emirates |
| SG | Singapore |
| NL | Netherlands |
| SE | Sweden |
| CH | Switzerland |
| IT | Italy |
| ES | Spain |
| KR | South Korea |
| ZA | South Africa |

### 8.2 Origin Domain Name Examples

| Domain | Type | Notes |
|--------|------|-------|
| `my-app-load-balancer-1234567890.us-east-1.elb.amazonaws.com` | ELB/ALB | Auto-generated DNS name |
| `my-bucket.s3.us-east-1.amazonaws.com` | S3 bucket | Regional S3 endpoint |
| `my-bucket.s3.amazonaws.com` | S3 bucket | Legacy global endpoint |
| `static.example.com` | Custom HTTP | User's own server |
| `api.example.com` | Custom HTTP | API server |
| `media.example.com` | Custom HTTP | Media server |
| `ec2-54-123-45-67.compute-1.amazonaws.com` | EC2 | EC2 public DNS |
| `app.mycompany.com` | Custom HTTP | Corporate app server |

### 8.3 AWS Region Codes (for origin shield, etc.)

| Code | Name |
|------|------|
| us-east-1 | US East (N. Virginia) |
| us-east-2 | US East (Ohio) |
| us-west-1 | US West (N. California) |
| us-west-2 | US West (Oregon) |
| eu-west-1 | Europe (Ireland) |
| eu-central-1 | Europe (Frankfurt) |
| eu-west-2 | Europe (London) |
| ap-southeast-1 | Asia Pacific (Singapore) |
| ap-northeast-1 | Asia Pacific (Tokyo) |
| ap-southeast-2 | Asia Pacific (Sydney) |

### 8.4 Price Class → Region Mapping

| Price Class | Edge Locations Included |
|-------------|------------------------|
| PriceClass_100 | US, Canada, Europe |
| PriceClass_200 | PriceClass_100 + South Africa, Kenya, Middle East, India, Singapore, Japan, Australia, New Zealand |
| PriceClass_All | All global edge locations |

### 8.5 HTTP Error Codes for Custom Error Responses

| Code | Description |
|------|-------------|
| 400 | Bad Request |
| 403 | Forbidden |
| 404 | Not Found |
| 405 | Method Not Allowed |
| 414 | URI Too Long |
| 416 | Range Not Satisfiable |
| 500 | Internal Server Error |
| 502 | Bad Gateway |
| 503 | Service Unavailable |
| 504 | Gateway Timeout |

### 8.6 Viewer Protocol Version History

| Version Value | Description |
|---------------|-------------|
| SSLv3 | Deprecated — insecure |
| TLSv1 | Legacy |
| TLSv1_2016 | TLS 1.0 with updated ciphers |
| TLSv1.1_2016 | TLS 1.1 with updated ciphers |
| TLSv1.2_2018 | TLS 1.2 with 2018 cipher set |
| TLSv1.2_2019 | TLS 1.2 with 2019 cipher set |
| TLSv1.2_2021 | TLS 1.2 with 2021 cipher set (default) |
| TLSv1.2_2025 | TLS 1.2 with 2025 cipher set |
| TLSv1.3_2025 | TLS 1.3 with 2025 cipher set |

---

## 9. Sources

| URL | What It Contributed |
|-----|---------------------|
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_DistributionConfig.html | Full DistributionConfig schema: all fields, types, required/optional, constraints for each config element including origins, cache behaviors, aliases, geo-restriction, custom errors, viewer certificate |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_CreateDistribution.html | CreateDistribution request/response syntax, error codes (DistributionAlreadyExists, TooManyDistributions, InvalidArgument, etc.), response structure with ETag |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_Distribution.html | Distribution response entity: Id, ARN, Status, DomainName, InProgressInvalidationBatches, LastModifiedTime, ETag semantics |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_Origin.html | Origin entity fields: DomainName, Id, ConnectionAttempts, ConnectionTimeout, CustomOriginConfig, S3OriginConfig, OriginShield, OriginPath |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_CustomOriginConfig.html | Custom origin config: HTTPPort, HTTPSPort, OriginProtocolPolicy, OriginReadTimeout, OriginKeepaliveTimeout, OriginSslProtocols, IpAddressType |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_DefaultCacheBehavior.html | Default cache behavior: TargetOriginId, ViewerProtocolPolicy, AllowedMethods, TrustedKeyGroups, TTL fields, Compress, SmoothStreaming |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_CacheBehavior.html | Cache behavior: same fields as default + PathPattern, plus order-dependency semantics |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_ViewerCertificate.html | ViewerCertificate: ACMCertificateArn, IAMCertificateId, CloudFrontDefaultCertificate, SSLSupportMethod, MinimumProtocolVersion, mutual exclusivity rules |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_GeoRestriction.html | GeoRestriction: RestrictionType (none/whitelist/blacklist), ISO 3166-1 alpha-2 country code items |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_CustomErrorResponse.html | CustomErrorResponse: ErrorCode, ResponsePagePath, ResponseCode, ErrorCachingMinTTL, valid error code set |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_OriginGroup.html | OriginGroup: FailoverCriteria with StatusCodes, Members with primary/secondary OriginId, SelectionCriteria |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_Invalidation.html | Invalidation entity: Id, Status (InProgress/Completed), CreateTime, InvalidationBatch |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_InvalidationBatch.html | InvalidationBatch: CallerReference (idempotency), Paths (Quantity + Items), reuse semantics |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_UpdateDistribution.html | UpdateDistribution: IfMatch/ETag concurrency control, full replacement semantics, response with new ETag |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_DeleteDistribution.html | DeleteDistribution: requires disabled distribution + IfMatch, errors (DistributionNotDisabled, InvalidIfMatchVersion) |
| https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cloudfront-limits.html | All quotas/limits: 500 distributions/account, 100 origins/distribution, 75 cache behaviors, 100 CNAMEs, 10 origin groups, 150 invalidation paths/sec, 2 dedicated IP SSL certs, TTL ranges, connection ranges |
| https://awsfundamentals.com/errors/cloudfront | CloudFront error codes list: 152 error codes; confirmed InvalidArgument, DistributionAlreadyExists, TooManyDistributions, DistributionNotDisabled, InvalidIfMatchVersion, CNAMEAlreadyExists, InvalidationBatchAlreadyExists |
| https://docs.aws.amazon.com/cloudfront/latest/APIReference/API_S3OriginConfig.html | S3OriginConfig: OriginAccessIdentity field for S3-specific origins |

---

## Research Conclusion

The CloudFrontCDN environment bridges the gap between DnsManager (DNS resolution) and CloudVM (compute/storage), creating a natural three-tier cloud infrastructure benchmark suite. Its API surface is among the deepest in AWS — with 20+ tools and 9 entities connected by a dense network of rules, dependencies, and constraints. The distribution's InProgress→Deployed lifecycle with ETag-based concurrency, origin failover via origin groups, path-pattern-based cache routing, geo-restriction, custom error handling, and cache invalidation combine to create a rich, multi-step planning environment. The complexity is authentic — every rule and dependency maps to real AWS CloudFront behavior, not artificial difficulty.