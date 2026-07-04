## 1. Existing-Environment Analysis

**Current coverage (single environment):**
- **CloudVM** (domain: `resource`): A comprehensive cloud infrastructure management system covering virtual machines (EC2-like), block storage (EBS-like volumes), snapshots, machine images (AMIs), security groups and rules, key pairs, regions, and zones. It spans compute, storage, and basic networking constructs.

**What is missing — gaps identified:**

| Gap Type | Observation |
|---|---|
| **Counterpart** | CloudVM launches instances with IP addresses but has no way to map domain names to those IPs. DNS is the natural counterpart — you create instances, then you need DNS records so clients can reach them. |
| **Adjacent system** | Security groups control network traffic at the instance level, but DNS routing policies (failover, weighted, geolocation) control traffic at the domain level. Health checking bridges the two. |
| **Domain coverage** | The `ip` domain, `security` domain, `code` domain, `finance` domain, and many others are completely uncovered. DNS management falls squarely in the `ip` domain. |
| **Complexity gap** | CloudVM is rich in entity count but primarily "create/describe/delete" with simple state machines (pending→running→stopped→terminated). DNS adds routing policies, health checks with multiple types, DNSSEC chains of trust, change-batch transactional semantics, and cross-entity dependency graphs — a different kind of complexity. |

**Thin coverage areas:**
- The VPC entity in CloudVM is a singleton placeholder (`vpc_id: "default"`). Real cloud networking (subnets, route tables, internet/NAT gateways) is absent.
- No domain registration or identity management systems exist.
- No monitoring, alerting, or observability tools.

## 2. Proposed Research Directions

### Direction A: DNS Manager (Domain: `ip`)
A Route53/Cloudflare-inspired DNS management environment. Covers hosted zones, resource record sets of many types, routing policies (simple, weighted, failover, geolocation, latency, multivalue, IP-based), health checks (HTTP/HTTPS/TCP/CLOUDWATCH_METRIC/CALCULATED), DNSSEC signing with key-signing keys, and change-batch transactional semantics. Natural counterpart to CloudVM.

### Direction B: Identity & Access Manager (Domain: `security`)
An AWS IAM-inspired environment. Covers users, groups, roles, policies (JSON policy documents with effect/action/resource/condition), permission boundaries, service-linked roles, and cross-account trust relationships. Adjacent to CloudVM's security groups (network-level → identity-level).

### Direction C: Container Registry & Orchestration (Domain: `resource`)
A Docker Hub / ECR / ECS-inspired environment. Covers container images, repositories, tags, manifests, layers, registries, authentication tokens, and task/service definitions. Richer variant of CloudVM with a different abstraction layer.

### Commitment: **Direction A — DNS Manager (Domain: `ip`)**

**Why:** (1) It is the most natural counterpart to CloudVM — instances need DNS to be reachable by name, so the two environments compose naturally into multi-step scenarios (launch instance → assign IP → create DNS record → attach health check → configure failover routing). (2) The `ip` domain is currently entirely uncovered. (3) Real-world DNS APIs (Route53, Cloudflare) have exceptional depth: 16+ record types, 8 routing policies, 5 health check types, DNSSEC with KSK lifecycle, change-batch transactional guarantees, delegation sets, and hard quota limits — yielding rich, non-trivial complexity. (4) DNS has well-documented, mature APIs ideal for grounding the design.

**Name:** `DnsManager`
**Domain:** `ip`

## 3. Overview

DnsManager is a DNS management environment modeled on Amazon Route 53 (with additional inspiration from Cloudflare DNS). It lets users manage domain name resolution through hosted zones, resource record sets, health checks, and DNSSEC signing.

**Core resources and their relationships:**

```
Account
  └── HostedZone (public or private; for a domain like example.com)
        ├── ResourceRecordSet (A, AAAA, CNAME, MX, TXT, NS, SRV, etc.)
        │     └── can have routing policy: simple | weighted | failover | geolocation | latency | multivalue | ip_based | geoproximity
        ├── KeySigningKey (for DNSSEC, max 2 per zone)
        └── ChangeInfo (tracks propagation state PENDING → INSYNC)
  └── HealthCheck (standalone resource referenced by record sets)
        ├── types: HTTP | HTTPS | HTTP_STR_MATCH | HTTPS_STR_MATCH | TCP | CLOUDWATCH_METRIC | CALCULATED
        └── CALCULATED type aggregates child health checks
  └── CidrCollection (for IP-based routing, max 5 per account)
        └── CidrBlock (up to 1000 per collection)
```

- A **HostedZone** is a container for DNS records for a domain. Creating one auto-generates NS (4 name servers) and SOA records.
- **ResourceRecordSets** define how DNS queries are answered. They have a name, type, TTL, and value(s). Non-simple records require a `SetIdentifier` and can optionally reference a `HealthCheck`.
- **HealthChecks** monitor endpoint health and can be associated with failover, weighted, latency, geolocation, multivalue, and IP-based records.
- **DNSSEC** signing is enabled per hosted zone after creating at least one KeySigningKey (KSK).
- All changes use a **ChangeBatch** with transactional semantics — either all changes in a batch succeed or none do.

## 4. Research Findings

### 4.1 Hosted Zones

- Created via `CreateHostedZone` with a domain name and a unique `CallerReference` (idempotency token, 1-128 chars).
- Auto-creates a default SOA record and 4 NS records for public zones.
- Status: `PENDING` while propagating → `INSYNC` when ready.
- Two types: **public** (internet-facing) and **private** (associated with a VPC).
- Domain name max length: 1024 chars.
- Cannot convert public ↔ private; must recreate.
- Hosted zone ID format: `/hostedzone/Z1PA6795UKMFR9` (max 32 chars).
- Soft limit: 500 hosted zones per AWS account (can be raised).
- Records limit: 10,000 per hosted zone (can be raised with additional charges).
- Cannot create hosted zone for a TLD (top-level domain like `.com`).

### 4.2 Resource Record Sets (DNS Records)

- **Supported types**: A, AAAA, CAA, CNAME, DS, HTTPS, MX, NAPTR, NS, PTR, SOA, SPF, SRV, SSHFP, SVCB, TLSA, TXT.
- **Key constraints**:
  - CNAME cannot exist at zone apex.
  - CNAME cannot coexist with any other record type at the same name.
  - A/AAAA and CNAME cannot share the same name (Cloudflare rule).
  - MX value must reference an A/AAAA record, not a CNAME (RFC 2181).
  - TTL: 0-2147483647 seconds (Route53).
  - Max 400 `ResourceRecord` elements per record set.
  - Max 100 records with same name+type for geolocation/latency/weighted/multivalue/IP-based.
  - Max 30 records with same name+type for geoproximity.
- **Routing policies** (8 total):
  - **Simple**: one record, no special routing.
  - **Weighted**: integer weight (0-255), routes proportionally.
  - **Failover**: PRIMARY or SECONDARY, active-passive.
  - **Geolocation**: routes by continent/country/subdivision.
  - **Geoproximity**: routes by coordinates or AWS region, with bias (-99 to 99).
  - **Latency**: routes to lowest-latency AWS region.
  - **Multivalue Answer**: returns up to 8 healthy records at random.
  - **IP-based**: routes by CIDR blocks (needs CidrCollection).
- Non-simple policies require `SetIdentifier` (unique within the record's name+type group).
- **Alias records**: Route53 extension pointing to AWS resources (CloudFront, S3, ELB, etc.). Can be used at zone apex. Has `EvaluateTargetHealth` flag.

### 4.3 Change Batches

- `ChangeResourceRecordSets` takes a change batch (list of changes).
- Each change has action: `CREATE`, `DELETE`, or `UPSERT`.
- **Transactional**: all changes succeed or none do.
- Max 1,000 `ResourceRecord` elements per request (counted double for UPSERT).
- Max 32,000 characters across all `Value` elements (double-counted for UPSERT).
- Rate limit: 5 requests/second per account overall; sequential requests for same zone blocked until prior completes (`PriorRequestNotComplete`).
- Propagation: typically completes within 60 seconds.

### 4.4 Health Checks

- Types: `HTTP`, `HTTPS`, `HTTP_STR_MATCH`, `HTTPS_STR_MATCH`, `TCP`, `CLOUDWATCH_METRIC`, `CALCULATED`.
- Key config parameters:
  - `IPAddress` (endpoint IPv4) or `FullyQualifiedDomainName`.
  - `Port` (1-65535, default 80 for HTTP/HTTPS_STR_MATCH, default 443 for HTTPS).
  - `ResourcePath` (e.g., `/health`).
  - `RequestInterval`: 10 or 30 seconds.
  - `FailureThreshold`: 1-10 (default 3).
  - `SearchString`: for HTTP[S]_STR_MATCH types.
  - `Regions`: health checkers from selected regions (up to 8 regions).
  - `Inverted`: flips pass/fail.
  - `MeasureLatency`: records latency data.
  - `EnableSNI`: for HTTPS checks.
  - `InsufficientDataHealthStatus`: `Healthy`, `Unhealthy`, or `LastKnownStatus`.
- CALCULATED type: monitors child health checks (max 255). `HealthThreshold` controls how many must be healthy.
- CLOUDWATCH_METRIC type: monitors a CloudWatch alarm.
- Limit: 200 active health checks per account.
- Rate limit: 1 `CreateHealthCheck` per 2 seconds.
- Health check status: `Success` or `Failure` per health checker region.

### 4.5 DNSSEC

- Enabled per hosted zone via `EnableHostedZoneDNSSEC`.
- Requires at least one `KeySigningKey` (KSK) with `ACTIVE` status.
- Max 2 KSKs per hosted zone.
- KSK statuses: `ACTIVE`, `INACTIVE`, `ACTION_NEEDED`, `INTERNAL_FAILURE`.
- Prerequisites: zone must use Route53 name servers (HostedZonePartiallyDelegated error otherwise).
- DNSSEC also requires DS records in the parent zone to establish chain of trust.

### 4.6 CIDR Collections (for IP-based routing)

- Max 5 per account.
- Each collection contains locations with CIDR blocks.
- Max 1,000 CIDR blocks per collection.
- Referenced by IP-based routing records via `CidrRoutingConfig` (collection ID + location name).

### 4.7 Reusable Delegation Sets

- Allow reuse of the same 4 name servers across multiple hosted zones.
- Max 100 per account.
- Max 100 hosted zones per delegation set.

### 4.8 Limits (Representative)

| Entity | Limit |
|---|---|
| Hosted zones per account | 500 (soft) |
| Records per hosted zone | 10,000 (soft) |
| Records per record set (values) | 400 |
| Health checks per account | 200 (soft) |
| KSKs per hosted zone | 2 |
| CIDR collections per account | 5 |
| CIDR blocks per collection | 1,000 |
| Change batch ResourceRecord elements | 1,000 |
| Change batch Value characters | 32,000 |
| API rate (all Route53) | 5 req/s per account |
| CreateHealthCheck rate | 1 req/2s |

## 5. Entities

### 5.1 `HostedZone`
**Purpose:** Container for DNS records for a domain.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `hosted_zone_id` | string | Auto-generated, format `Z[0-9A-Z]{13}` | — | Unique identifier |
| `name` | string | Max 1024 chars, fully qualified domain (e.g. `example.com.`); trailing dot optional | — | The domain name |
| `caller_reference` | string | 1-128 chars | — | Idempotency token |
| `comment` | string | Max 256 chars | `""` | Optional description |
| `is_private` | boolean | — | `false` | Whether this is a private hosted zone |
| `vpc_id` | string | Required if `is_private=true`; format `vpc-...` | `null` | Associated VPC |
| `resource_record_set_count` | integer | ≥ 2 (always includes NS + SOA) | — | Count of records in zone |
| `state` | string | One of: `pending`, `insync` | `pending` | Propagation status |
| `dnssec_enabled` | boolean | — | `false` | Whether DNSSEC signing is active |
| `name_servers` | list of strings | Exactly 4 for public zones | Auto-assigned | Authoritative name servers |
| `created_at` | string (ISO 8601) | — | — | Creation timestamp |

### 5.2 `ResourceRecordSet`
**Purpose:** A DNS record that defines how traffic is routed for a domain/subdomain.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `record_set_id` | string | Auto-generated | — | Unique identifier |
| `hosted_zone_id` | string | FK → HostedZone | — | Parent zone |
| `name` | string | Max 1024 chars; FQDN or relative | — | Domain/subdomain name |
| `type` | string | One of: `A`, `AAAA`, `CAA`, `CNAME`, `DS`, `HTTPS`, `MX`, `NAPTR`, `NS`, `PTR`, `SOA`, `SPF`, `SRV`, `SSHFP`, `SVCB`, `TLSA`, `TXT` | — | DNS record type |
| `ttl` | integer | 0-2147483647 | `300` | Time-to-live in seconds |
| `values` | list of strings | Max 400 values; value format depends on type | `[]` | Record values |
| `set_identifier` | string | Required for non-simple routing; 1-128 chars, unique per name+type group | `null` | Distinguishes records with same name/type |
| `routing_policy` | string | One of: `simple`, `weighted`, `failover`, `geolocation`, `latency`, `multivalue`, `ip_based`, `geoproximity` | `simple` | Routing policy |
| `weight` | integer | 0-255; only for `weighted` | `null` | Proportion of traffic |
| `failover_mode` | string | `PRIMARY` or `SECONDARY`; only for `failover` | `null` | Active-passive designation |
| `geo_continent` | string | Two-letter continent code (AF, AN, AS, EU, NA, OC, SA); only for `geolocation` | `null` | Continent for geolocation |
| `geo_country` | string | Two-letter country code (ISO 3166-1 alpha-2) | `null` | Country for geolocation |
| `geo_subdivision` | string | Subdivision code; only for `geolocation` | `null` | State/province for geolocation |
| `geo_region` | string | AWS region code (e.g., `us-east-1`); only for `latency` | `null` | Region for latency-based routing |
| `geo_bias` | integer | -99 to 99; only for `geoproximity` | `0` | Bias to shift traffic |
| `geo_coordinates` | string | Format `lat,lon` (decimal degrees); only for `geoproximity` | `null` | Coordinates for geoproximity |
| `cidr_collection_id` | string | FK → CidrCollection; only for `ip_based` | `null` | CIDR collection reference |
| `cidr_location_name` | string | Only for `ip_based` | `null` | Location within CIDR collection |
| `is_alias` | boolean | — | `false` | Whether this is an alias record |
| `alias_target_hosted_zone_id` | string | Only if `is_alias=true` | `null` | Target hosted zone for alias |
| `alias_target_dns_name` | string | Only if `is_alias=true` | `null` | Target DNS name for alias |
| `evaluate_target_health` | boolean | Only if `is_alias=true` | `false` | Check target health for alias |
| `multi_value_answer` | boolean | Only for `multivalue` | `false` | Enable multivalue answer |
| `health_check_id` | string | FK → HealthCheck; optional | `null` | Associated health check |
| `created_at` | string (ISO 8601) | — | — | Creation timestamp |

### 5.3 `HealthCheck`
**Purpose:** Monitors endpoint health for use with routing policies.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `health_check_id` | string | Auto-generated, format `[0-9a-f]{12,}` | — | Unique identifier |
| `caller_reference` | string | 1-64 chars, unique | — | Idempotency token |
| `type` | string | One of: `HTTP`, `HTTPS`, `HTTP_STR_MATCH`, `HTTPS_STR_MATCH`, `TCP`, `CLOUDWATCH_METRIC`, `CALCULATED` | — | Health check type |
| `ip_address` | string | IPv4 dotted decimal; required for HTTP/HTTPS/TCP types | `null` | Endpoint IP |
| `fully_qualified_domain_name` | string | Max 255 chars; domain of endpoint | `null` | Endpoint domain name |
| `port` | integer | 1-65535 | `80` (HTTP) / `443` (HTTPS) | Endpoint port |
| `resource_path` | string | Max 255 chars, starts with `/` | `"/"` | Path for HTTP/HTTPS checks |
| `search_string` | string | Max 255 chars; only for HTTP[S]_STR_MATCH | `null` | String to search in response body |
| `request_interval` | integer | 10 or 30 | `30` | Seconds between checks |
| `failure_threshold` | integer | 1-10 | `3` | Consecutive failures to mark unhealthy |
| `measure_latency` | boolean | — | `false` | Whether to measure latency |
| `inverted` | boolean | — | `false` | Invert pass/fail status |
| `disabled` | boolean | — | `false` | Disable the health check |
| `enable_sni` | boolean | Only for HTTPS types | `true` | Enable SNI |
| `regions` | list of strings | Valid AWS regions; max 8 | `[]` | Health checker regions |
| `insufficient_data_health_status` | string | `Healthy`, `Unhealthy`, `LastKnownStatus` | `LastKnownStatus` | Status when insufficient data |
| `health_threshold` | integer | 1-255; only for CALCULATED type | `null` | Number of children that must be healthy |
| `child_health_checks` | list of strings | Max 255; only for CALCULATED type | `[]` | IDs of child health checks |
| `cloudwatch_alarm_name` | string | Only for CLOUDWATCH_METRIC type | `null` | CloudWatch alarm name |
| `cloudwatch_alarm_region` | string | Only for CLOUDWATCH_METRIC type | `null` | CloudWatch alarm region |
| `version` | integer | Incremented on each update | `1` | Health check version |
| `created_at` | string (ISO 8601) | — | — | Creation timestamp |

### 5.4 `KeySigningKey`
**Purpose:** Used for DNSSEC signing of a hosted zone.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `key_signing_key_id` | string | Auto-generated | — | Unique identifier |
| `hosted_zone_id` | string | FK → HostedZone | — | Parent hosted zone |
| `name` | string | 3-128 chars, alphanumeric + hyphens | — | KSK name |
| `status` | string | One of: `active`, `inactive`, `action_needed`, `internal_failure` | `active` | KSK status |
| `key_algorithm` | integer | One of: 13 (ECC), 8 (RSA) | `13` | DNSSEC signing algorithm |
| `created_at` | string (ISO 8601) | — | — | Creation timestamp |

### 5.5 `CidrCollection`
**Purpose:** Groups CIDR blocks for IP-based routing.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `collection_id` | string | Auto-generated | — | Unique identifier |
| `name` | string | 1-64 chars | — | Collection name |
| `created_at` | string (ISO 8601) | — | — | Creation timestamp |

### 5.6 `CidrBlock`
**Purpose:** A CIDR block within a collection location.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `block_id` | string | Auto-generated | — | Unique identifier |
| `collection_id` | string | FK → CidrCollection | — | Parent collection |
| `location_name` | string | 1-64 chars | — | Location name within collection |
| `cidr` | string | Valid CIDR notation (e.g., `203.0.113.0/24`) | — | IP range |

### 5.7 `ChangeInfo`
**Purpose:** Tracks propagation status of a change operation.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `change_id` | string | Auto-generated, format `/change/C1PA6795UKMFR9` | — | Unique identifier |
| `status` | string | `pending` or `insync` | `pending` | Propagation status |
| `comment` | string | Max 256 chars | `""` | Optional comment |
| `submitted_at` | string (ISO 8601) | — | — | Submission timestamp |

## 6. Tools

### Zone Operations

#### `create_hosted_zone`
**Parameters:**
- `name` (string, required): Domain name (e.g., `example.com`). Max 1024 chars.
- `caller_reference` (string, required): Unique idempotency token. 1-128 chars.
- `comment` (string, default `""`): Max 256 chars.
- `is_private` (boolean, default `false`): Whether it's a private hosted zone.
- `vpc_id` (string, default `null`): Required if `is_private=true`. Format `vpc-xxxxxxxx`.
- `delegation_set_id` (string, default `null`): Optional reusable delegation set ID.

**Behavior:** Creates a hosted zone. For public zones, auto-creates NS record (4 name servers) and SOA record. State → `pending` → `insync` after propagation. If `is_private=true` and `vpc_id` is provided, associates the VPC.

**Returns:** `HostedZone` object + `ChangeInfo` + `DelegationSet` (name servers).

**Errors:**
- `HostedZoneAlreadyExists`: Same `caller_reference` already used.
- `InvalidDomainName`: Domain name invalid (e.g., TLD).
- `ConflictingDomainExists`: Overlapping delegation set name servers.
- `TooManyHostedZones`: Account limit reached (500).
- `DelegationSetNotReusable`: Delegation set ID does not exist.

#### `delete_hosted_zone`
**Parameters:**
- `hosted_zone_id` (string, required): Zone to delete.

**Behavior:** Deletes the hosted zone. **Fails if the zone has any record sets other than NS and SOA.** Returns `ChangeInfo`.

**Errors:**
- `NoSuchHostedZone`: Zone ID not found.
- `HostedZoneNotEmpty`: Zone contains non-NS/SOA records.
- `PriorRequestNotComplete`: Another request in progress for this zone.

#### `get_hosted_zone`
**Parameters:**
- `hosted_zone_id` (string, required): Zone to retrieve.

**Returns:** `HostedZone` details + name servers + (if private) VPC.

**Errors:** `NoSuchHostedZone`

#### `list_hosted_zones`
**Parameters:**
- `max_items` (integer, default `100`): Max results.
- `marker` (string, default `null`): Pagination marker.

**Returns:** List of `HostedZone` objects.

### Record Set Operations

#### `change_resource_record_sets`
**Parameters:**
- `hosted_zone_id` (string, required): Zone containing the records.
- `changes` (list of dicts, required): Each dict has:
  - `action` (string, required): `CREATE`, `DELETE`, or `UPSERT`.
  - `record_set` (dict, required): The resource record set spec.
- `comment` (string, default `""`): Batch comment.

**Behavior:** Transactional batch — all changes succeed or none. Validates record set constraints (CNAME rules, type-specific value formats, routing policy requirements). Max 1,000 ResourceRecord elements, max 32,000 chars total values (double-counted for UPSERT).

**Returns:** `ChangeInfo` with `status: "pending"`.

**Errors:**
- `NoSuchHostedZone`: Zone not found.
- `InvalidChangeBatch`: List of validation error messages (CNAME at apex, missing SetIdentifier for non-simple, duplicate delete, etc.).
- `NoSuchHealthCheck`: Referenced health check not found.
- `PriorRequestNotComplete`: Another change in progress for the same zone.
- `InvalidInput`: Malformed record value.

#### `list_resource_record_sets`
**Parameters:**
- `hosted_zone_id` (string, required): Zone to list.
- `max_items` (integer, default `100`): Max results.
- `start_record_name` (string, default `null`): Pagination start name.
- `start_record_type` (string, default `null`): Pagination start type.
- `start_record_identifier` (string, default `null`): Pagination start identifier.

**Returns:** List of `ResourceRecordSet` objects.

### Health Check Operations

#### `create_health_check`
**Parameters:**
- `caller_reference` (string, required): Unique idempotency token. 1-64 chars.
- `type` (string, required): `HTTP`, `HTTPS`, `HTTP_STR_MATCH`, `HTTPS_STR_MATCH`, `TCP`, `CLOUDWATCH_METRIC`, or `CALCULATED`.
- `ip_address` (string, default `null`): IPv4 address. Required for HTTP/HTTPS/TCP unless FQDN provided.
- `fully_qualified_domain_name` (string, default `null`): Endpoint domain name.
- `port` (integer, default depends on type): Endpoint port.
- `resource_path` (string, default `"/"`): Path for HTTP/HTTPS checks.
- `search_string` (string, default `null`): String to search (HTTP[S]_STR_MATCH only).
- `request_interval` (integer, default `30`): 10 or 30 seconds.
- `failure_threshold` (integer, default `3`): 1-10.
- `measure_latency` (boolean, default `false`): Whether to record latency.
- `inverted` (boolean, default `false`): Invert pass/fail.
- `disabled` (boolean, default `false`): Start disabled.
- `enable_sni` (boolean, default `true`): Enable SNI.
- `regions` (list, default `[]`): Health checker regions.
- `insufficient_data_health_status` (string, default `"LastKnownStatus"`): Fallback status.
- `health_threshold` (integer, default `null`): For CALCULATED type.
- `child_health_checks` (list, default `[]`): For CALCULATED type (max 255).
- `cloudwatch_alarm_name` (string, default `null`): For CLOUDWATCH_METRIC type.
- `cloudwatch_alarm_region` (string, default `null`): For CLOUDWATCH_METRIC type.

**Behavior:** Creates a health check. For HTTP/HTTPS types, validates IP/FQDN/port. For CALCULATED, validates child health checks exist. For CLOUDWATCH_METRIC, validates alarm name/region.

**Returns:** `HealthCheck` object with ID, version, caller reference, and config.

**Errors:**
- `HealthCheckAlreadyExists`: Same caller reference with different settings.
- `TooManyHealthChecks`: Account limit (200) reached.
- `InvalidInput`: Missing required fields for type.

#### `update_health_check`
**Parameters:**
- `health_check_id` (string, required): Target health check.
- Same config fields as `create_health_check` (all optional, only provided fields update).

**Behavior:** Updates mutable health check settings. Increments version. Cannot change `type` or swap between non-CALCULATED/CALCULATED types.

**Errors:**
- `NoSuchHealthCheck`
- `InvalidInput`

#### `delete_health_check`
**Parameters:**
- `health_check_id` (string, required): Health check to delete.

**Behavior:** Deletes the health check. Fails if associated with any resource record set.

**Errors:**
- `NoSuchHealthCheck`
- `HealthCheckInUse`: Still referenced by one or more record sets.

#### `get_health_check_status`
**Parameters:**
- `health_check_id` (string, required): Health check to query.

**Returns:** List of `HealthCheckObservation` objects (one per health checker region), each with `ip_address`, `region`, `status` (string description), and `checked_time`.

**Errors:**
- `NoSuchHealthCheck`
- `InvalidInput` (for calculated health checks — not supported).

#### `list_health_checks`
**Parameters:**
- `max_items` (integer, default `100`): Max results.
- `marker` (string, default `null`): Pagination marker.

**Returns:** List of `HealthCheck` objects.

### DNSSEC Operations

#### `enable_hosted_zone_dnssec`
**Parameters:**
- `hosted_zone_id` (string, required): Zone to enable DNSSEC on.

**Behavior:** Enables DNSSEC signing. Requires at least one KSK in `active` status. Zone must use Route53 name servers (not third-party DNS).

**Returns:** `ChangeInfo` (propagation).

**Errors:**
- `NoSuchHostedZone`
- `DNSSECNotFound`: No KSK exists.
- `KeySigningKeyWithActiveStatusNotFound`: No active KSK.
- `HostedZonePartiallyDelegated`: Zone uses non-Route53 name servers.
- `InvalidKeySigningKeyStatus`: KSK in failure state.

#### `disable_hosted_zone_dnssec`
**Parameters:**
- `hosted_zone_id` (string, required): Zone to disable DNSSEC.

**Behavior:** Disables DNSSEC signing. Does not delete KSKs.

**Returns:** `ChangeInfo`.

#### `create_key_signing_key`
**Parameters:**
- `hosted_zone_id` (string, required): Zone for the KSK.
- `name` (string, required): KSK name. 3-128 chars, alphanumeric + hyphens.
- `key_algorithm` (integer, default `13`): `13` (ECC) or `8` (RSA).

**Behavior:** Creates a new KSK with status `active`. Max 2 KSKs per hosted zone.

**Returns:** `KeySigningKey` object + `ChangeInfo`.

**Errors:**
- `TooManyKeySigningKeys`: Already 2 KSKs.
- `InvalidArgument`: Name or algorithm invalid.
- `NoSuchHostedZone`

#### `deactivate_key_signing_key`
**Parameters:**
- `hosted_zone_id` (string, required): Parent zone.
- `key_signing_key_id` (string, required): KSK to deactivate.

**Behavior:** Changes KSK status from `active` to `inactive`.

**Errors:**
- `InvalidKeySigningKeyStatus`: KSK already inactive or in failure.

#### `delete_key_signing_key`
**Parameters:**
- `hosted_zone_id` (string, required): Parent zone.
- `key_signing_key_id` (string, required): KSK to delete.

**Behavior:** Deletes a KSK. Must be in `inactive` status first.

**Errors:**
- `InvalidKeySigningKeyStatus`: KSK still active.

### CIDR Collection Operations

#### `create_cidr_collection`
**Parameters:**
- `name` (string, required): Collection name. 1-64 chars.

**Returns:** `CidrCollection` object.

**Errors:** `TooManyCidrCollections` (limit 5).

#### `change_cidr_collection`
**Parameters:**
- `collection_id` (string, required): Collection to modify.
- `changes` (list, required): Each with `action` (`PUT` or `DELETE_IF_EXISTS`), `location_name`, `cidr_list`.

**Behavior:** Adds or removes CIDR blocks in a collection. Max 1,000 CIDR blocks per collection.

**Errors:** `CidrCollectionVersionMismatch`, `TooManyCidrBlocks`.

#### `list_cidr_collections`
**Parameters:**
- `max_items` (integer, default `100`): Max results.

**Returns:** List of `CidrCollection` objects.

### Change/Status Operations

#### `get_change`
**Parameters:**
- `change_id` (string, required): Change ID (format `/change/C1PA6795UKMFR9`).

**Returns:** `ChangeInfo` with current `status` (`pending` | `insync`).

## 7. Complexity Design

### Resource Lifecycles & State Machines

**HostedZone lifecycle:**
```
[create_hosted_zone] → pending → (propagation) → insync
                      ↓ (if error)
                     failed (cleanup needed)
[delete_hosted_zone] → (must be empty except NS+SOA) → deleted
```

**Change propagation:**
```
[change_resource_record_sets] → pending → (≤60s) → insync
  · While pending, subsequent changes to same zone get PriorRequestNotComplete error
```

**HealthCheck lifecycle:**
```
[create_health_check] → active / disabled
[update_health_check] → active (if disabled=false) or disabled (if disabled=true)
[delete_health_check] → (must have no referencing record sets) → deleted
```

**KeySigningKey lifecycle:**
```
[create_key_signing_key] → active
[deactivate_key_signing_key] → active → inactive
[delete_key_signing_key] → (must be inactive first) → deleted
```

**DNSEC zone state:**
```
[enable_hosted_zone_dnssec] → dnssec_enabled=false → (requires active KSK) → dnssec_enabled=true
[disable_hosted_zone_dnssec] → dnssec_enabled=true → dnssec_enabled=false
```

### Rules

1. **Zone apex CNAME prohibition.**
   A user tries to create a CNAME record at the zone apex (e.g., `example.com` with type `CNAME`). This must fail because DNS standards forbid a CNAME at the root of a zone. The user must use an alias record or an A/AAAA record instead.

2. **CNAME exclusivity.**
   A user creates a CNAME record for `www.example.com`. Any subsequent attempt to create any other record type (A, MX, TXT, etc.) at `www.example.com` must fail. Similarly, if an A record exists at `api.example.com`, trying to create a CNAME at `api.example.com` must fail.

3. **SetIdentifier requirement for non-simple policies.**
   A user creates a weighted record at `www.example.com` with `weight=10` but omits `set_identifier`. The operation must fail — every record with a non-simple routing policy (weighted, failover, geolocation, latency, multivalue, ip_based, geoproximity) requires a unique `SetIdentifier` within its name+type group.

4. **Failover record pairing.**
   A user creates a failover `PRIMARY` record for `www.example.com` but never creates a `SECONDARY` record for the same name+type. The system should warn (or, in strict mode, reject creating a single failover record without its counterpart), because failover routing requires both primary and secondary to function correctly.

5. **Geolocation conflict — overlapping subdivisions.**
   A user creates a geolocation record for `EU` (continent) and another for `DE` (country within Europe). Queries from Germany are ambiguous. The system should enforce that more-specific locations (country, subdivision) within a broader location (continent) are mutually exclusive for the same name+type. Higher specificity wins in practice, but the configuration should either be warned against or rejected.

6. **Weighted routing with zero-weight semantics.**
   A user sets a weighted record's weight to `0`. This means the record never receives traffic unless all non-zero-weight records are unhealthy. The system should document but not reject this; however, if all records in a weighted set have weight `0`, DNS queries return `NXDOMAIN` (no answer), which may surprise users.

7. **Alias record at zone apex — target validation.**
   A user creates an alias record at the zone apex pointing to an S3 bucket or CloudFront distribution. The `alias_target_hosted_zone_id` must match the actual hosted zone ID of the target AWS resource. An incorrect zone ID must cause the operation to fail because Route53 cannot route correctly.

8. **MX record target must not be a CNAME.**
   A user creates an MX record for `example.com` with target `mail.example.com`, where `mail.example.com` is a CNAME. Per RFC 2181, this must fail. The MX record target must resolve to an A or AAAA record.

9. **Health check association requires SetIdentifier.**
   A user attempts to associate a health check with a simple routing policy record. This must fail because health checks are only meaningful when used with failover, weighted, latency, geolocation, multivalue, or IP-based routing — all of which require a `SetIdentifier`.

10. **CALCULATED health check circular dependency.**
    A user creates CALCULATED health check A with child [B], and CALCULATED health check B with child [A]. This creates an infinite loop. The system must detect and reject circular CALCULATED health check references.

11. **KSK count and status constraints.**
    A user tries to create a third KSK for a hosted zone. This fails (max 2). A user tries to delete an ACTIVE KSK. This fails — it must be deactivated first. A user tries to enable DNSSEC when no KSKs exist. This fails with `DNSSECNotFound`.

12. **Zone deletion requires emptiness.**
    A user tries to delete a hosted zone that contains user-created record sets (beyond the auto-created NS and SOA). The operation fails with `HostedZoneNotEmpty`. The user must first delete or move all record sets out of the zone.

### Dependencies

1. **Create record → HostedZone must exist and be `insync`.**
   Before any record can be created in a zone, the zone must have propagated (`state=insync`). Attempting to add records to a `pending` zone must fail with `PriorRequestNotComplete`.

2. **Create record with health_check_id → HealthCheck must exist.**
   If `health_check_id` is specified, the referenced health check must exist. If the health check is deleted while referenced, the record set continues to function but health data is no longer available.

3. **Create failover/weighted/latency/geolocation/multivalue record → SetIdentifier must be unique within name+type group.**
   Two records with same name+type and different SetIdentifiers can coexist. But if SetIdentifier duplicates, the operation must fail.

4. **CALCULATED health check → all child health checks must exist.**
   Every `child_health_check_id` in a CALCULATED health check must reference an existing health check. If a child is deleted, the CALCULATED health check enters a degraded state.

5. **EnableHostedZoneDNSSEC → at least one KSK must be ACTIVE.**
   Enabling DNSSEC without an active KSK fails. If the last active KSK is deactivated while DNSSEC is enabled, the zone enters a warning state.

6. **Create KSK → HostedZone must exist and not already have 2 KSKs.**
   The 2-KSK-per-zone limit is enforced at creation time.

7. **IP-based routing record → CidrCollection and CidrBlock must exist.**
   The `cidr_collection_id` and `location_name` must reference an existing collection with at least one CIDR block in that location.

8. **Associate VPC with private zone → VPC must not already be associated with another zone with the same domain name.**
   A VPC can only be associated with one private hosted zone for a given domain name.

9. **Delete HealthCheck → must not be referenced by any ResourceRecordSet.**
   If any record set has this health check's ID in its `health_check_id` field, deletion fails with `HealthCheckInUse`.

10. **Delete hosted zone by referencing delegation set → delegation set must exist.**
    If `delegation_set_id` is provided when creating a zone, the delegation set must exist and have fewer than 100 associated zones.

### Constraints

1. **Record value format constraints per type:**
   - A records: value must be a valid IPv4 address (dotted decimal, e.g., `192.0.2.1`).
   - AAAA records: value must be a valid IPv6 address (RFC 5952 format, e.g., `2001:db8::1`).
   - MX records: value format `priority hostname` — priority 0-65535, hostname must be FQDN.
   - SRV records: value format `priority weight port hostname` — all numeric except hostname.
   - TXT records: max 255 chars per string, max 4,000 chars total. Quoted strings with escape codes.
   - CAA records: format `flags tag "value"` — flags 0 or 128, tag in [issue, issuewild, iodef].
   - NS records at zone delegation: must match the actual name servers assigned to the child zone.

2. **TTL granularity:**
   TTL must be a whole integer between 0 and 2,147,483,647 seconds. Route53 uses this value directly — no rounding.

3. **Health check creation rate limit:**
   At most one `create_health_check` request can succeed per 2-second window per account. A burst of 3 requests in 1 second will see the 2nd and 3rd fail with throttling.

4. **API rate limit:**
   All Route53 API requests are limited to 5 requests per second per account. Exceeding this returns a throttling error (`Code: Throttling`, `Message: Rate exceeded`). The environment should model this explicitly with a per-account rate counter.

5. **Record name length constraints:**
   Each label (segment between dots) in a domain name can be at most 63 characters. The total domain name can be at most 253 characters (without trailing dot) or 254 characters (with trailing dot) per RFC 1035.

6. **Change batch size limits:**
   A single `change_resource_record_sets` request cannot exceed 1,000 ResourceRecord elements (counted as 2 per UPSERT action) or 32,000 characters of Value data (counted as 2 per UPSERT character). These are hard limits — exceeding either fails the entire batch.

7. **Private hosted zone VPC limit:**
   Max 300 VPCs can be associated with a single private hosted zone.

8. **Health check regions:**
   At most 8 health checker regions can be configured for a single health check. Valid regions include: `us-west-1`, `us-west-2`, `us-east-1`, `eu-west-1`, `ap-southeast-1`, `ap-southeast-2`, `ap-northeast-1`, `sa-east-1`, `eu-central-1`, `ap-south-1`, `ap-northeast-2`, `ap-northeast-3`, `eu-west-2`, `eu-west-3`, `eu-north-1`, `ca-central-1`.

9. **Name uniqueness within hosted zone:**
   Two hosted zones with the same domain name can exist (example.com is a common test case), but there is a hard limit on how many zones can share the same name (effectively a small number, e.g., 5). Beyond that, `DelegationSetNotAvailable` is returned.

10. **Simultaneous operations on the same zone:**
    If a `change_resource_record_sets` request is in progress for a zone (status `pending`), any subsequent request for the same zone is rejected with `PriorRequestNotComplete` until the first completes.

## 8. Reference Data

### Predefined Hosted Zones (Reference-like Seed Data)

| Domain | Type | Comment |
|---|---|---|
| `example.com.` | public | Default root domain |
| `test.example.com.` | public | Subdomain test zone |
| `internal.example.com.` | private (vpc-default) | Internal services |

### Machine Types (NS Records — Name Server Reference)

| Name Server | Zone |
|---|---|
| `ns-2048.awsdns-64.com` | AWS DNS |
| `ns-2049.awsdns-65.net` | AWS DNS |
| `ns-2050.awsdns-66.org` | AWS DNS |
| `ns-2051.awsdns-67.co.uk` | AWS DNS |
| `ns-100.awsdns-12.com` | AWS DNS |
| `ns-101.awsdns-13.net` | AWS DNS |
| `ns-102.awsdns-14.org` | AWS DNS |
| `ns-103.awsdns-15.co.uk` | AWS DNS |

### Supported Health Check Regions

| Region Code | Description |
|---|---|
| `us-west-1` | US West (N. California) |
| `us-west-2` | US West (Oregon) |
| `us-east-1` | US East (N. Virginia) |
| `eu-west-1` | Europe (Ireland) |
| `eu-central-1` | Europe (Frankfurt) |
| `ap-southeast-1` | Asia Pacific (Singapore) |
| `ap-southeast-2` | Asia Pacific (Sydney) |
| `ap-northeast-1` | Asia Pacific (Tokyo) |
| `ap-south-1` | Asia Pacific (Mumbai) |
| `sa-east-1` | South America (São Paulo) |

### Geolocation Country Codes (Sample)

| Code | Country | Continent |
|---|---|---|
| `US` | United States | `NA` |
| `CA` | Canada | `NA` |
| `DE` | Germany | `EU` |
| `FR` | France | `EU` |
| `GB` | United Kingdom | `EU` |
| `JP` | Japan | `AS` |
| `AU` | Australia | `OC` |
| `BR` | Brazil | `SA` |
| `IN` | India | `AS` |
| `ZA` | South Africa | `AF` |

### Continent Codes

| Code | Continent |
|---|---|
| `AF` | Africa |
| `AN` | Antarctica |
| `AS` | Asia |
| `EU` | Europe |
| `NA` | North America |
| `OC` | Oceania |
| `SA` | South America |

### Supported DNS Record Types with Value Format Examples

| Type | Value Format Example | Notes |
|---|---|---|
| A | `192.0.2.44` | IPv4 address |
| AAAA | `2001:db8:85a3::8a2e:370:7334` | IPv6 address |
| CAA | `0 issue "letsencrypt.org"` | Flags Tag "Value" |
| CNAME | `hostname.example.com` | Target hostname |
| MX | `10 mail.example.com` | Priority Hostname |
| NS | `ns1.example.com` | Name server hostname |
| PTR | `hostname.example.com` | Reverse DNS |
| SOA | `ns1.example.com hostmaster.example.com 1 7200 900 1209600 86400` | MNAME RNAME SERIAL REFRESH RETRY EXPIRE MINIMUM |
| SPF | `"v=spf1 ip4:192.168.0.0/16 -all"` | TXT-format SPF |
| SRV | `10 5 80 hostname.example.com` | Priority Weight Port Target |
| SSHFP | `1 1 09F6A01D2175742B257C6B98B7C72C44C4040683` | Algorithm HashType Fingerprint |
| TLSA | `0 0 1 d2abde240d7cd3ee6b4b28c54df034b97983a1d16e8a410e4561cb106618e971` | CertUsage Selector MatchType AssocData |
| TXT | `"v=spf1 ip4:192.168.0.1/16 -all"` | Quoted string |
| DS | `123 4 5 1234567890abcdef1234567890abc` | KeyTag Algorithm DigestType Digest |

## 9. Sources

| URL | What it contributed |
|---|---|
| https://docs.aws.amazon.com/Route53/latest/APIReference/API_CreateHostedZone.html | Full request/response syntax for hosted zone creation, field constraints (Name max 1024, CallerReference 1-128), zone types (public/private), auto-generated NS/SOA records, VPC association, and all error types. |
| https://docs.aws.amazon.com/Route53/latest/APIReference/API_ChangeResourceRecordSets.html | Transactional change batch semantics, action types (CREATE/DELETE/UPSERT), all routing policy syntax variants (failover, weighted, geolocation, latency, multivalue, IP-based, geoproximity, alias), SetIdentifier requirement, PriorRequestNotComplete behavior. |
| https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/ResourceRecordTypes.html | Complete list of 17 supported DNS record types with value format specifications, CNAME exclusivity rules, MX target constraints, TXT string length limits (255/4000), CAA format. |
| https://docs.aws.amazon.com/Route53/latest/APIReference/API_CreateHealthCheck.html | 7 health check types, all config fields (IPAddress, FQDN, Port, ResourcePath, SearchString, FailureThreshold, etc.), CALCULATED type with child health checks, CLOUDWATCH_METRIC type, rate limit (1 per 2 seconds), 200 account limit. |
| https://docs.aws.amazon.com/Route53/latest/APIReference/API_EnableHostedZoneDNSSEC.html | DNSSEC enable/disable, HostedZonePartiallyDelegated error, KSK status requirements, prerequisites. |
| https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/DNSLimitations.html | All quota values: 500 zones, 10K records/zone, 400 values/record, 200 health checks, 2 KSKs/zone, 5 CIDR collections, 1K CIDR blocks, 5 req/s API rate, 1K ResourceRecord elements per batch, 32K chars per batch. |
| https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/routing-policy.html | 8 routing policies with descriptions and use cases: simple, failover, geolocation, geoproximity, latency, IP-based, multivalue, weighted. |
| https://docs.aws.amazon.com/Route53/latest/APIReference/API_GetHealthCheckStatus.html | Health check status response format per health checker region, limitation that CALCULATED checks cannot use this API. |
| https://developers.cloudflare.com/dns/manage-dns-records/reference/dns-record-types/ | Cloudflare DNS record type reference, A/AAAA/CNAME conflict rules, proxy status field, TTL constraints. |
| https://developers.cloudflare.com/api/resources/dns/subresources/records/ | Cloudflare DNS records API endpoint structure, record field definitions. |
| https://developers.cloudflare.com/api/resources/zones/methods/create/ | Cloudflare zone creation, account association, domain name length limits per RFC 1035 (253 chars total, 63 per label). |
| https://docs.aws.amazon.com/Route53/latest/APIReference/API_CreateKeySigningKey.html | KSK creation, max 2 per hosted zone, algorithm types (13=ECC, 8=RSA), name constraints (3-128 chars). |
| https://docs.aws.amazon.com/Route53/latest/APIReference/API_GetChange.html | ChangeInfo structure (Id, Status, SubmittedAt), propagation status tracking (pending→insync). |
| https://en.wikipedia.org/wiki/List_of_DNS_record_types | DNS record type registry, RFC references for each type. |