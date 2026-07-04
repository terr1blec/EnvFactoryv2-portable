# 1. Existing-Environment Analysis

## Covered Domains

| Domain | Environments | Level of Coverage |
|---|---|---|
| **finance** | PaymentGate, PaymentGateway, PaymentHub, SubManager | Heavy — 4 environments, all Stripe-based payment/subscription processing |
| **resource** | CloudFrontCDN, CloudInfraManager, CloudVM | Moderate — compute VMs (2 variants) + CDN, but no object storage |
| **ip** | DnsManager | Light — DNS only |
| **security** | IAManager | Light — IAM only |
| **social_media, academic, legal, health, business, code, energy, environment, agriculture, travel, film, gaming** | None | **Uncovered** |

## Gap Analysis

**1. Adjacent systems gap — Object Storage missing from the resource ecosystem.** CloudFrontCDN explicitly references S3 bucket origins (`s3_origin_config`) but does not model S3 itself. CloudVM/CloudInfraManager model *block* storage (EBS volumes), not *object* storage. The natural counterpart is an S3-style object storage service.

**2. Counterparts gap — Certificate management (ACM) missing.** CloudFrontCDN has a `ViewerCertificate` entity but no certificate lifecycle management. DnsManager handles DNS which is needed for DNS validation of certificates.

**3. Domain coverage gap — The `code` domain is entirely empty.** No code repository, CI/CD, or code review environment exists. GitHub/GitLab-style APIs offer rich complexity (repos, pull requests, CI pipelines, branch protection, webhooks).

**4. Domain coverage gap — The `travel` domain is entirely empty.** Flight/hotel/car booking systems have complex state machines, inventory management, cancellation policies, and payment integration.

**5. Complexity gap — No `social_media` domain.** Twitter/Facebook-style APIs offer feed generation, content moderation, follower graphs, notifications — rich but different complexity from infrastructure APIs.

# 2. Proposed Research Directions

## Candidate 1: BucketManager — AWS S3 Object Storage (domain: `resource`)
The most natural adjacent system to CloudFrontCDN (which references S3 bucket origins), CloudVM/CloudInfraManager (block storage), and a fitting complement to the AWS-centric pattern. S3 has an enormously rich API: bucket CRUD, object CRUD, versioning, lifecycle policies, bucket policies, CORS, static website hosting, multipart uploads, encryption, object locking, and tags.

## Candidate 2: CertManager — AWS ACM Certificate Management (domain: `security`)
Directly adjacent to CloudFrontCDN (needs HTTPS certificates) and DnsManager (DNS validation). Rich lifecycle: certificate request → pending validation (DNS/email) → issued → renewed → expired. Complex dependencies on Route53 for DNS validation and CloudFront/ALB for deployment.

## Candidate 3: CodeRepo — GitHub-style Code Repository (domain: `code`)
A completely uncovered domain. Repositories, branches, pull requests, code reviews, CI pipelines, webhooks, deploy keys, branch protection rules, issue tracking. Very different complexity from infrastructure APIs.

**Commitment: I commit to Candidate 1 — BucketManager (S3 Object Storage).** 
Rationale: (a) It is the most natural adjacent system to CloudFrontCDN (which has `s3_origin_config` but no actual S3). (b) It fills the gap between block storage (CloudVM) and content delivery (CloudFrontCDN) with the missing object storage layer. (c) S3 is one of the most feature-rich AWS services — lifecycle rules, versioning, multipart uploads, bucket policies, encryption, object locking, and website hosting provide enormous scope for complexity design. (d) It matches the existing AWS-service modeling pattern used by DnsManager, CloudFrontCDN, CloudVM, and IAManager.

**Name:** `BucketManager`  
**Domain:** `resource`

# 3. Overview

BucketManager simulates the AWS S3 (Simple Storage Service) API for object storage. Users manage **Buckets** (containers for data) and **Objects** (files/data stored within buckets). The environment supports:

- **Bucket lifecycle**: Create, list, get, delete buckets with globally-unique names, regional placement, tags, and Object Lock configuration.
- **Object operations**: Put, get, delete objects with various storage classes, server-side encryption, metadata, and tagging. Copy objects between buckets.
- **Versioning**: Enable/suspend versioning per bucket, creating multiple versions of objects. Delete markers for versioned buckets.
- **Multipart uploads**: Initiate → upload parts → complete or abort. Required for objects >5 GB.
- **Lifecycle rules**: Configure rules that transition objects between storage classes or expire them based on age, prefix, tags, or size.
- **Bucket policies**: Apply JSON-based IAM-like policies to control access to buckets and objects.
- **Static website hosting**: Configure a bucket as a static website with index/error documents and routing rules.
- **CORS**: Configure cross-origin resource sharing rules.
- **Encryption**: SSE-S3, SSE-KMS, and SSE-C encryption at rest.
- **Object Lock**: Write-once-read-many (WORM) protection with governance/compliance retention and legal holds.
- **Tagging**: Apply key-value tags to both buckets and objects.
- **Block Public Access**: Bucket-level and account-level settings to prevent public access.

## Core Resources and Relationships

```
Bucket (1) ──has many──> Object (many)
  │                        │
  ├── VersioningConfig     ├── ObjectVersion (if versioned)
  ├── LifecycleRules       ├── ObjectTag
  ├── BucketPolicy         ├── ObjectACL
  ├── WebsiteConfig        └── RestoreRequest (if archived)
  ├── CORSConfig
  ├── EncryptionConfig
  ├── ObjectLockConfig
  ├── PublicAccessBlock
  └── BucketTags

MultipartUpload (1) ──has many──> UploadPart (many)
```

# 4. Research Findings

### Bucket Naming Rules
- Globally unique across all AWS accounts and regions (in the shared global namespace)
- 3–63 characters, lowercase letters, numbers, periods, hyphens
- Must start/end with letter or number
- No IP address formatting, no adjacent periods
- Reserved prefixes: `xn--`, `sthree-`, `amzn-s3-demo-`
- Reserved suffixes: `-s3alias`, `--ol-s3`, `.mrap`, `--x-s3`, `--table-s3`

### Object Key Naming
- UTF-8 encoded, max 1,024 bytes
- Safe characters: alphanumeric, `/`, `!`, `-`, `_`, `.`, `*`, `'`, `(`, `)`
- Case-sensitive
- Prefix/delimiter (`/`) creates logical hierarchy

### Storage Classes
| Class | Min Storage Duration | Use Case |
|---|---|---|
| STANDARD | None | Frequently accessed data |
| INTELLIGENT_TIERING | 30 days | Unknown/changing patterns |
| STANDARD_IA | 30 days | Infrequent access |
| ONEZONE_IA | 30 days | Infrequent, non-critical |
| GLACIER | 90 days | Archived, retrieval minutes-hours |
| DEEP_ARCHIVE | 180 days | Archived, retrieval 12-48 hours |

Transition waterfall: STANDARD → STANDARD_IA → GLACIER → DEEP_ARCHIVE (one-way, must follow order with minimum durations)

### Versioning
- Three states: unversioned (default), Enabled, Suspended
- Once enabled, a unique VersionId is generated for every object write
- Suspended stops new version IDs; existing versions persist
- Cannot be disabled once enabled (only suspended)
- Delete operations on versioned buckets create delete markers

### Multipart Upload Flow
1. `CreateMultipartUpload` → returns `UploadId`
2. `UploadPart` (×N, each 5 MB–5 GB except last) → returns `ETag` and `PartNumber`
3. `CompleteMultipartUpload` (with list of part ETags) → assembles object
4. `AbortMultipartUpload` (cancels, cleans up parts)

Object size limits: single PUT ≤5 GB; multipart ≤50 TB; each part ≥5 MB (except last)

### Lifecycle Rules
- Up to 1,000 rules per bucket
- Each rule: ID, Filter (prefix, tags, size), Status (Enabled/Disabled)
- Actions: Transition (to class after N days) and Expiration (delete after N days)
- NoncurrentVersionTransition/Expiration for versioned buckets
- AbortIncompleteMultipartUpload (days after initiation)
- Minimum 30 days before transition to STANDARD_IA or ONEZONE_IA
- Minimum transition days between successive storage classes

### Bucket Policies
- JSON format using IAM policy language (Version, Statement with Effect, Principal, Action, Resource, Condition)
- Resource ARN pattern: `arn:aws:s3:::bucket-name` or `arn:aws:s3:::bucket-name/*`
- Deny overrides Allow
- Supports condition keys: `aws:SourceIp`, `aws:SecureTransport`, `s3:x-amz-acl`, etc.

### Encryption
- **SSE-S3**: AES-256, managed by S3 (default)
- **SSE-KMS**: AWS KMS managed keys (`aws:kms`)
- **SSE-C**: Customer-provided encryption keys

### Object Lock
- Requires versioning enabled
- Retention modes: GOVERNANCE (can be bypassed with special permission) and COMPLIANCE (no bypass)
- Legal hold: ON/OFF, no expiration
- Default retention settings at bucket level

### Quotas and Limits
- Default 100 buckets per account (up to 10,000 with quota increase)
- Object size: 0 bytes to 50 TB (multipart) or 5 GB (single PUT)
- Object metadata: up to 2,000 bytes of user-defined metadata
- Tags: max 10 per bucket, max 10 per object
- Multipart uploads: max 10,000 parts per upload
- Delete objects: max 1,000 keys per request

# 5. Entities

## Bucket
**Purpose:** Root-level container for objects. Always owned by a single account. Created in a region.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| bucket_id | string | Auto-generated, prefix `bucket-` + uuid | — | Unique identifier |
| name | string | 3–63 chars, lowercase alphanumeric/hyphen/period, globally unique | — | DNS-compliant bucket name |
| region | string | One of supported regions: us-east-1, us-west-2, eu-west-1, etc. | us-east-1 | AWS region where bucket is created |
| created_at | string | ISO 8601 | — | Creation timestamp |
| arn | string | Auto-generated: `arn:aws:s3:::name` | — | Amazon Resource Name |
| object_lock_enabled | boolean | Immutable after creation | false | Whether Object Lock is enabled on this bucket |
| owner_id | string | Auto-assigned | — | Account identifier that owns the bucket |
| versioning_status | string | "Unversioned" \| "Enabled" \| "Suspended" | "Unversioned" | Current versioning state |
| mfa_delete_enabled | boolean | Only meaningful when versioning=Enabled | false | MFA delete protection |
| block_public_acls | boolean | — | true | Block public ACLs |
| block_public_policy | boolean | — | true | Block public bucket policies |
| ignore_public_acls | boolean | — | true | Ignore public ACLs |
| restrict_public_buckets | boolean | — | true | Restrict public buckets |
| tags | dict | Max 10 key-value pairs | {} | Cost allocation and ABAC tags |

## S3Object
**Purpose:** A file (data + metadata) stored in a bucket. The fundamental storage unit.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| object_id | string | Auto-generated | — | Unique identifier |
| bucket_id | string | FK to Bucket | — | Parent bucket |
| key | string | 1–1024 bytes UTF-8, case-sensitive, may contain `/` prefix | — | Object key (filename/path) |
| size_bytes | integer | Min 0, max 50 TB (5,368,709,120,000 bytes) | — | Object size in bytes |
| etag | string | Auto-generated, MD5 hash hex string | — | Entity tag for concurrency control |
| storage_class | string | STANDARD \| STANDARD_IA \| ONEZONE_IA \| INTELLIGENT_TIERING \| GLACIER \| DEEP_ARCHIVE | STANDARD | Storage class |
| content_type | string | MIME type, max 255 chars | "binary/octet-stream" | Standard HTTP Content-Type |
| content_encoding | string | — | null | Standard HTTP Content-Encoding |
| content_disposition | string | — | null | Standard HTTP Content-Disposition |
| cache_control | string | — | null | Standard HTTP Cache-Control |
| expires | string | ISO 8601 | null | Standard HTTP Expires |
| server_side_encryption | string | "AES256" \| "aws:kms" \| null | null | SSE algorithm |
| ssekms_key_id | string | ARN format, required if encryption="aws:kms" | null | KMS key identifier |
| sse_customer_algorithm | string | "AES256" | null | SSE-C algorithm |
| metadata | dict | Max 2,000 bytes total, keys prefixed `x-amz-meta-` | {} | User-defined metadata |
| is_encrypted | boolean | Auto-derived | false | Whether object is encrypted |
| last_modified | string | ISO 8601 | — | Last modification timestamp |
| created_at | string | ISO 8601 | — | Creation timestamp |

## ObjectVersion
**Purpose:** Represents a specific version of an object in a versioning-enabled bucket.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| version_id | string | Auto-generated, UUID format | — | Unique version identifier (or "null" for suspended buckets) |
| object_id | string | FK to S3Object | — | Parent object |
| bucket_id | string | FK to Bucket | — | Parent bucket |
| key | string | Same as S3Object key | — | Object key |
| size_bytes | integer | — | — | Size of this version |
| etag | string | — | — | MD5 hash of this version |
| storage_class | string | Same options as S3Object | — | Storage class of this version |
| is_latest | boolean | — | true | Whether this is the current version |
| is_delete_marker | boolean | — | false | Whether this version is a delete marker |
| last_modified | string | ISO 8601 | — | When this version was created |
| legal_hold_status | string | "ON" \| "OFF" | "OFF" | Legal hold status |
| retention_mode | string | "GOVERNANCE" \| "COMPLIANCE" \| null | null | Object lock retention mode |
| retain_until_date | string | ISO 8601, required if retention_mode set | null | Retention expiration |

## MultipartUpload
**Purpose:** Tracks an in-progress multipart upload session.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| upload_id | string | Auto-generated, UUID | — | Unique identifier for this upload session |
| bucket_id | string | FK to Bucket | — | Target bucket |
| key | string | 1–1024 bytes | — | Object key being uploaded |
| initiated_at | string | ISO 8601 | — | Creation timestamp |
| storage_class | string | Same as S3Object options | STANDARD | Storage class for completed object |
| initiated_by | string | Account identifier | — | Who initiated the upload |
| is_aborted | boolean | — | false | Whether upload was aborted |
| is_completed | boolean | — | false | Whether upload was completed |

## UploadPart
**Purpose:** Represents a single part of a multipart upload.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| upload_id | string | FK to MultipartUpload | — | Parent upload session |
| part_number | integer | 1–10000 | — | Part number (1-indexed) |
| size_bytes | integer | Min 5 MB (except last part) | — | Part size |
| etag | string | Auto-generated MD5 | — | Part ETag |
| last_modified | string | ISO 8601 | — | Upload timestamp |

## LifecycleRule
**Purpose:** Defines a rule for transitioning or expiring objects based on age, prefix, tags, or size.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| rule_id | string | 1–255 chars, unique per bucket | Auto-generated | Rule identifier |
| bucket_id | string | FK to Bucket | — | Parent bucket |
| status | string | "Enabled" \| "Disabled" | "Enabled" | Whether the rule is active |
| filter_prefix | string | Max 1024 chars | null | Object key prefix filter |
| filter_tags | list[dict] | Max 10 tags | [] | Tag-based filter {Key, Value} |
| filter_object_size_greater_than | integer | ≥0 bytes | null | Minimum object size |
| filter_object_size_less_than | integer | ≥0 bytes | null | Maximum object size |
| transition_days | integer | ≥0 | null | Days from creation to transition |
| transition_storage_class | string | STANDARD_IA \| ONEZONE_IA \| GLACIER \| DEEP_ARCHIVE \| INTELLIGENT_TIERING | null | Target storage class |
| expiration_days | integer | ≥0 | null | Days from creation to delete |
| expiration_date | string | ISO 8601 | null | Specific date to expire |
| expired_object_delete_marker | boolean | Only for versioned buckets | null | Auto-expire delete markers |
| noncurrent_transition_days | integer | ≥0 | null | Days noncurrent to transition |
| noncurrent_transition_storage_class | string | Same as transition_storage_class | null | Target for noncurrent versions |
| noncurrent_expiration_days | integer | ≥0 | null | Days noncurrent to delete |
| newer_noncurrent_versions | integer | ≥1 | null | Keep N latest noncurrent versions |
| abort_incomplete_upload_days | integer | ≥1 | null | Days after initiation to abort |

## BucketPolicy
**Purpose:** JSON-based access policy document attached to a bucket.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| bucket_id | string | FK to Bucket (1:1) | — | Parent bucket |
| policy_document | string (JSON) | Max 20 KB, valid IAM policy JSON | null | The policy document (Version, Statement[]) |
| version | string | "2012-10-17" | "2012-10-17" | Policy language version |

## WebsiteConfig
**Purpose:** Configures the bucket for static website hosting.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| bucket_id | string | FK to Bucket (1:1) | — | Parent bucket |
| index_document | string | Required, 1–1024 chars | null | Index document filename (e.g., "index.html") |
| error_document | string | 0–1024 chars | null | Custom error document |
| redirect_all_requests_to_hostname | string | Valid hostname | null | Redirect all requests |
| redirect_all_requests_to_protocol | string | "http" \| "https" | null | Protocol for redirect |
| routing_rules | list[dict] | Max 50 rules | [] | Advanced redirect rules |

## CORSConfig
**Purpose:** Cross-Origin Resource Sharing configuration for the bucket.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| bucket_id | string | FK to Bucket (1:1) | — | Parent bucket |
| cors_rules | list[dict] | Max 100 rules | [] | Array of CORS rule objects |

## ObjectLockConfig
**Purpose:** Default Object Lock settings on a bucket.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| bucket_id | string | FK to Bucket (1:1) | — | Parent bucket (must have object_lock_enabled=true) |
| default_retention_mode | string | "GOVERNANCE" \| "COMPLIANCE" | null | Default retention mode |
| default_retention_days | integer | 1–36500 | null | Default retention period in days |

## BucketTag & ObjectTag
**Purpose:** Key-value metadata tags for cost allocation and access control.

## RestoreRequest
**Purpose:** Tracks the restoration of an archived (GLACIER or DEEP_ARCHIVE) object.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| object_version_id | string | FK to ObjectVersion | — | The archived version being restored |
| days | integer | 1–365 | — | Duration the copy is available |
| tier | string | "Expedited" \| "Standard" \| "Bulk" | "Standard" | Retrieval tier |
| status | string | "in_progress" \| "completed" | "in_progress" | Restoration status |
| expiry_date | string | ISO 8601 | — | When the temp copy expires |
| requested_at | string | ISO 8601 | — | When restore was initiated |

# 6. Tools

## Bucket Operations

### create_bucket
**Parameters:** name (required), region (optional, default "us-east-1"), object_lock_enabled (optional, default false), tags (optional)
**Behavior:** Validates name uniqueness globally, naming rules, and account bucket quota. Creates bucket with default Block Public Access settings. Returns created Bucket.
**Errors:** BucketAlreadyExists (409), BucketAlreadyOwnedByYou (409), TooManyBuckets.

### list_buckets
**Parameters:** None
**Behavior:** Returns all buckets owned by the account.
**Returns:** Array of Bucket objects.

### get_bucket
**Parameters:** bucket_name (required)
**Behavior:** Fetches bucket details by name.
**Errors:** NoSuchBucket (404).

### delete_bucket
**Parameters:** bucket_name (required)
**Behavior:** Deletes an empty bucket. Fails with BucketNotEmpty if objects or incomplete multipart uploads exist.
**Errors:** NoSuchBucket, BucketNotEmpty.

### put_bucket_versioning
**Parameters:** bucket_name (required), status ("Enabled"|"Suspended", required)
**Behavior:** Sets versioning state. Once Enabled, can only move to Suspended (not back to Unversioned). Cannot enable on buckets with object_lock_enabled=true (required at create time).
**Errors:** NoSuchBucket.

### get_bucket_versioning
**Parameters:** bucket_name (required)
**Returns:** Versioning status and MFA delete status.

### put_bucket_policy
**Parameters:** bucket_name (required), policy_document (JSON string, required), confirm_remove_self_bucket_access (optional, default false)
**Behavior:** Validates the policy JSON syntax. Applies the policy. If policy would remove owner access, requires confirm_remove_self_bucket_access=true.
**Errors:** NoSuchBucket, MalformedPolicy, InvalidPolicyDocument.

### get_bucket_policy
**Parameters:** bucket_name (required)
**Returns:** BucketPolicy object.
**Errors:** NoSuchBucket, NoSuchBucketPolicy (404) if no policy set.

### delete_bucket_policy
**Parameters:** bucket_name (required)
**Behavior:** Removes the policy from the bucket.

### put_bucket_lifecycle_configuration
**Parameters:** bucket_name (required), rules (list of LifecycleRule, required)
**Behavior:** Replaces all existing lifecycle rules with the new set. Validates rules: min durations between transitions, ID uniqueness, transition ordering (waterfall model), at least 30 days before STANDARD_IA/ONEZONE_IA. Max 1,000 rules.
**Errors:** NoSuchBucket, InvalidLifecycleConfiguration, MalformedXML.

### get_bucket_lifecycle_configuration
**Parameters:** bucket_name (required)
**Returns:** Array of LifecycleRule.
**Errors:** NoSuchBucket, NoSuchLifecycleConfiguration.

### delete_bucket_lifecycle
**Parameters:** bucket_name (required)
**Behavior:** Removes all lifecycle rules from the bucket.

### put_bucket_website
**Parameters:** bucket_name (required), index_document (required if no redirect_all), error_document (optional), redirect_all_requests_to (optional), routing_rules (optional, max 50)
**Behavior:** Configures bucket for static website hosting. Generates website endpoint URL.

### get_bucket_website
**Parameters:** bucket_name (required)
**Errors:** NoSuchBucket, NoSuchWebsiteConfiguration.

### delete_bucket_website
**Parameters:** bucket_name (required)

### put_bucket_cors
**Parameters:** bucket_name (required), cors_rules (list of rules, required, max 100)
**Behavior:** Sets CORS configuration.

### get_bucket_cors
**Parameters:** bucket_name (required)
**Errors:** NoSuchCorsConfiguration.

### delete_bucket_cors
**Parameters:** bucket_name (required)

### put_bucket_encryption
**Parameters:** bucket_name (required), encryption_rule (dict: "ApplyServerSideEncryptionByDefault" with "SSEAlgorithm" and optional "KMSMasterKeyID")
**Behavior:** Sets default encryption on the bucket.

### get_bucket_encryption
**Parameters:** bucket_name (required)

### delete_bucket_encryption
**Parameters:** bucket_name (required)

### put_public_access_block
**Parameters:** bucket_name (required), block_public_acls, block_public_policy, ignore_public_acls, restrict_public_buckets (all booleans)
**Behavior:** Sets Block Public Access settings at bucket level.

### get_public_access_block
**Parameters:** bucket_name (required)

### put_bucket_tagging
**Parameters:** bucket_name (required), tags (dict, max 10)
**Behavior:** Replaces all existing tags.

### get_bucket_tagging
**Parameters:** bucket_name (required)

### delete_bucket_tagging
**Parameters:** bucket_name (required)

## Object Operations

### put_object
**Parameters:** bucket_name (required), key (required, 1–1024 bytes), body (simulated as size_bytes, required), content_type, content_encoding, content_disposition, cache_control, expires, metadata, storage_class, server_side_encryption, ssekms_key_id, sse_customer_algorithm, tagging (dict, max 10 tags), object_lock_mode, object_lock_retain_until_date, object_lock_legal_hold_status, if_none_match (bool, default false)
**Behavior:** Stores object. If versioning is Enabled, creates new ObjectVersion. If Suspended, overwrites with "null" versionId. If unversioned, overwrites permanently. If if_none_match=true and key exists, returns 412 PreconditionFailed. Single PUT max 5 GB.
**Errors:** NoSuchBucket, PreconditionFailed (412), EntityTooLarge (if >5 GB), InvalidStorageClass, InvalidEncryption.

### get_object
**Parameters:** bucket_name (required), key (required), version_id (optional), if_match (optional, ETag), if_none_match (optional, ETag), if_modified_since (optional, ISO 8601), if_unmodified_since (optional, ISO 8601)
**Behavior:** Retrieves object metadata (body not actually returned, only fields). If version_id omitted, returns latest. If object is GLACIER/DEEP_ARCHIVE and not restored, returns InvalidObjectState error.
**Errors:** NoSuchBucket, NoSuchKey (404), InvalidObjectState, PreconditionFailed (412), NotModified (304).

### delete_object
**Parameters:** bucket_name (required), key (required), version_id (optional), bypass_governance_retention (optional, bool)
**Behavior:** If versioning Enabled, creates a delete marker (or permanently deletes if version_id specified). If versioning Suspended, marks "null" version as delete marker or permanently deletes. If unversioned, permanently deletes. Fails if Object Lock retention is active and not bypassed for GOVERNANCE mode.
**Errors:** NoSuchBucket, NoSuchKey, AccessDenied (if locked in COMPLIANCE mode).

### delete_objects
**Parameters:** bucket_name (required), objects (list of {Key, VersionId?}, max 1,000), quiet (bool, default false), bypass_governance_retention (optional, bool)
**Behavior:** Batch delete. Returns errors per-object in verbose mode, only errors in quiet mode. If any object is locked in COMPLIANCE mode, that individual delete fails.

### copy_object
**Parameters:** source_bucket (required), source_key (required), destination_bucket (required), destination_key (required), source_version_id (optional), metadata_directive ("COPY"|"REPLACE", default "COPY"), storage_class, server_side_encryption, tagging_directive ("COPY"|"REPLACE", default "COPY"), metadata, tagging, object_lock_mode, object_lock_retain_until_date, object_lock_legal_hold_status
**Behavior:** Copies object up to 5 GB in a single atomic operation. Copies metadata/tags unless REPLACE directive used. For >5 GB, returns EntityTooLarge (must use multipart upload copy).
**Errors:** NoSuchBucket, NoSuchKey, EntityTooLarge, InvalidRequest.

### head_object
**Parameters:** bucket_name (required), key (required), version_id (optional)
**Behavior:** Returns object metadata without the body. Same as get_object but without body.
**Errors:** NoSuchKey (or 404/403 based on permissions).

### put_object_tagging
**Parameters:** bucket_name (required), key (required), version_id (optional), tagging (dict, max 10 tags)
**Behavior:** Replaces all tags on an object/version.

### get_object_tagging
**Parameters:** bucket_name (required), key (required), version_id (optional)
**Returns:** Array of {Key, Value} tags.

### delete_object_tagging
**Parameters:** bucket_name (required), key (required), version_id (optional)
**Behavior:** Deletes all tags from an object/version.

### put_object_legal_hold
**Parameters:** bucket_name (required), key (required), version_id (optional), status ("ON"|"OFF", required)
**Behavior:** Sets or removes legal hold. Requires bucket with Object Lock enabled.
**Errors:** NoSuchBucket, NoSuchKey, AccessDenied, InvalidRequest (if Object Lock not enabled).

### put_object_retention
**Parameters:** bucket_name (required), key (required), version_id (optional), retention_mode ("GOVERNANCE"|"COMPLIANCE", required), retain_until_date (ISO 8601, required), bypass_governance_retention (optional, bool)
**Behavior:** Sets retention period. In GOVERNANCE mode, can be overridden with bypass flag. In COMPLIANCE mode, no bypass is possible.
**Errors:** NoSuchBucket, NoSuchKey, AccessDenied.

### restore_object
**Parameters:** bucket_name (required), key (required), version_id (optional), days (1–365, required), tier ("Expedited"|"Standard"|"Bulk", default "Standard")
**Behavior:** Initiates restoration of an archived (GLACIER/DEEP_ARCHIVE) object. Creates a RestoreRequest. Expedited only available for GLACIER (not DEEP_ARCHIVE). Standard: 3–5 hours (GLACIER) / 12 hours (DEEP_ARCHIVE). Bulk: 5–12 hours (GLACIER) / 48 hours (DEEP_ARCHIVE). Only one restore at a time per object version.
**Errors:** NoSuchBucket, NoSuchKey, InvalidObjectState, RestoreAlreadyInProgress.

## Multipart Upload Operations

### create_multipart_upload
**Parameters:** bucket_name (required), key (required), storage_class, server_side_encryption, metadata, tagging, object_lock_mode, object_lock_retain_until_date, object_lock_legal_hold_status
**Behavior:** Initiates a multipart upload. Returns upload_id. Max concurrent uploads per bucket: 1,000.
**Errors:** NoSuchBucket.

### upload_part
**Parameters:** bucket_name (required), key (required), upload_id (required), part_number (1–10000, required), content_length (integer in bytes, required)
**Behavior:** Uploads a part. Each part must be ≥5 MB (except the last part). Tracks via part_number and ETag. Max 10,000 parts per upload.
**Errors:** NoSuchUpload (404), EntityTooSmall (if <5 MB and not last part), InvalidPart.

### complete_multipart_upload
**Parameters:** bucket_name (required), key (required), upload_id (required), parts (list of {PartNumber, ETag}, required)
**Behavior:** Assembles all uploaded parts into the final object in order. Must include every part from 1 to N (gaps cause error). Parts must sum to the full object. Creates the final Object/Version.
**Errors:** NoSuchUpload, InvalidPart, InvalidPartOrder.

### abort_multipart_upload
**Parameters:** bucket_name (required), key (required), upload_id (required)
**Behavior:** Cancels the upload and cleans up all uploaded parts. Cannot be undone.
**Errors:** NoSuchUpload.

### list_parts
**Parameters:** bucket_name (required), key (required), upload_id (required), max_parts (1–1000, default 1000), part_number_marker (for pagination)
**Behavior:** Lists uploaded parts for an in-progress multipart upload.
**Errors:** NoSuchUpload.

### list_multipart_uploads
**Parameters:** bucket_name (required), prefix (optional), max_uploads (1–1000, default 1000), key_marker, upload_id_marker (for pagination)
**Behavior:** Lists in-progress multipart uploads in a bucket.
**Errors:** NoSuchBucket.

## List/Read Operations

### list_objects
**Parameters:** bucket_name (required), prefix (optional), delimiter (optional), max_keys (1–1000, default 1000), start_after (or marker, for pagination)
**Behavior:** Lists objects in the bucket. If delimiter="/", groups common prefixes as "folders". Returns up to 1,000 keys per request. Returns is_truncated and next_marker for continuation.
**Errors:** NoSuchBucket.

### list_object_versions
**Parameters:** bucket_name (required), prefix (optional), delimiter (optional), max_keys (1–1000, default 1000), key_marker, version_id_marker (for pagination)
**Behavior:** Lists all versions (including delete markers) for objects in a versioned bucket. Same pagination as list_objects but with version-aware markers.

## Lifecycle Simulation (internal/state-machine tool)

### simulate_lifecycle
**Parameters:** bucket_name (required), current_time (ISO 8601 timestamp, required)
**Behavior:** Evaluates all enabled lifecycle rules against all objects in the bucket. For each matching object: queues transitions and expirations based on creation age, noncurrent age, and filter conditions. Reports what actions would be taken at the given time. This is a simulation tool, not the real async lifecycle engine.

# 7. Complexity Design

## Resource Lifecycles and State Machines

### Bucket State
```
Created → {Active} → Deleted
```
A bucket exists only in Active state. It can be deleted only when it contains no objects and no incomplete multipart uploads.

### Versioning State Machine
```
Unversioned → Enabled ↔ Suspended
```
Once Enabled, a bucket cannot return to Unversioned. It can toggle between Enabled and Suspended. The first time versioning is enabled, a 15-minute propagation period is required before writes to avoid 404 errors.

### Object Version State (in versioned bucket)
```
Created (Current) → subsequent PUT makes it (Noncurrent) → eventually expired by lifecycle
                    → Delete creates DeleteMarker (Current) which can expire
```

### Multipart Upload State
```
Initiated → uploading parts → Complete → Object created
                            → Abort → parts cleaned up, upload removed
```
If lifecycle has `AbortIncompleteMultipartUpload`, uploads can be automatically aborted after N days.

### Object Lock State
```
No Lock → Lock Applied (GOVERNANCE or COMPLIANCE) → Retained until retain_until_date → Lock Expired
          → Legal Hold ON (no expiration) → Legal Hold OFF
```
GOVERNANCE mode: can be bypassed with bypass_governance_retention=true. COMPLIANCE mode: absolutely enforced, no bypass.

### Lifecycle Rule State Transition Constraints (Waterfall)
```
STANDARD ──> STANDARD_IA (min 30 days) ──> GLACIER (min 30 days from IA) ──> DEEP_ARCHIVE (min 90 days from GLACIER)
STANDARD ──> ONEZONE_IA (min 30 days)
STANDARD ──> INTELLIGENT_TIERING (min 0 days)
INTELLIGENT_TIERING ──> GLACIER (min 30 days in IT)
```

## Rules (condition → outcome policies)

**R1 — Global Bucket Name Uniqueness.** Every bucket name must be globally unique across all accounts and regions. Creating a bucket with a name that already exists (even if owned by a different simulated account) returns `BucketAlreadyExists`. Even if the same account tries to create the same name in a different region, it fails.

**R2 — Bucket Name Immutability.** Once a bucket is created, its name can never be changed. To "rename" a bucket, a user must delete it (and all objects) and create a new one with a different name.

**R3 — Versioning Irreversibility.** Once versioning is enabled on a bucket, it cannot be disabled — only suspended. Users who want to stop paying for version storage must either (a) create a lifecycle rule to expire noncurrent versions, or (b) delete the versioned objects individually.

**R4 — 15-Minute Versioning Propagation.** When versioning is first enabled, the environment simulates a 15-minute propagation delay. Any write (put or delete) operations during this window may fail with `NoSuchKey` on subsequent reads. The agent must wait before proceeding with writes after enabling versioning.

**R5 — Single Object PUT ≤ 5 GB; Larger Objects Require Multipart.** Attempting to put_object with size >5 GB returns `EntityTooLarge`. Objects >5 GB and up to 50 TB must use multipart upload. Each part in a multipart upload must be ≥5 MB (except the last part).

**R6 — Minimum Part Size in Multipart Uploads.** All upload_part calls except the last must have content_length >= 5 MB (5,242,880 bytes). The last part can be any size from 0 bytes to the remaining amount. Violations return `EntityTooSmall`.

**R7 — CompleteMultipartUpload Requires All Parts.** The parts list in complete_multipart_upload must include every part number from 1 to N (the largest part number in the upload). Gaps cause `InvalidPart` error. Parts must sum to the total expected content length.

**R8 — Lifecycle Transition Minimum Durations.** Transition rules must respect minimum days between classes: 30 days in STANDARD before STANDARD_IA, 30 days in STANDARD_IA before GLACIER, 90 days in total before GLACIER (i.e., at least 60 days from STANDARD to GLACIER if going through IA), 90 days total before DEEP_ARCHIVE (or 180 from GLACIER to DEEP_ARCHIVE). Violations return `InvalidLifecycleConfiguration`.

**R9 — Object Lock Requires Versioning.** To enable Object Lock on a bucket, `object_lock_enabled` must be set to true at bucket creation time (immutable). Versioning is automatically enabled for such buckets and cannot be suspended. Objects in these buckets cannot be deleted or overwritten during their retention period.

**R10 — COMPLIANCE Mode Cannot Be Overridden.** Objects locked in COMPLIANCE mode are absolutely immutable until the retain_until_date passes. No parameter or bypass flag can override this. GOVERNANCE mode objects can be deleted/overwritten only with `bypass_governance_retention=true`.

**R11 — Legal Hold Is Independent and Infinite.** A legal hold (ON/OFF) is independent of retention periods. An object with legal hold ON cannot be deleted even if the retention period has expired. Legal hold must be explicitly removed (set to OFF) before the object can be deleted.

**R12 — Delete Marker Behavior in Versioned Buckets.** When an object is deleted from a versioning-enabled bucket, a delete marker (a special version with `is_delete_marker=true` and no data) is created. The object is not actually deleted — the delete marker becomes the current version. To permanently delete an object, the agent must specify the version_id of the original object version (which removes it) AND the version_id of the delete marker (to remove the marker).

**R13 — Bucket Deletion Requires Emptiness.** A bucket can only be deleted if it has zero objects (across all versions) and zero incomplete multipart uploads. Listing all versions and all uploads and clearing them is a prerequisite for deletion.

**R14 — Block Public Access Overrides.** The four Block Public Access settings at the bucket level operate cumulatively. If `block_public_acls` is true, no ACL can grant public access. If `block_public_policy` is true, no bucket policy can grant public access. If `ignore_public_acls` is true, public ACLs are ignored even if they exist. If `restrict_public_buckets` is true, only AWS service principals and authorized accounts can access the bucket publicly. These settings can be changed at any time but take effect immediately.

**R15 — Copy Up To 5 GB Only.** The copy_object operation has a 5 GB limit. Objects larger than 5 GB must use multipart upload copy (UploadPartCopy), which is not implemented in this environment — so effectively, objects >5 GB cannot be copied.

**R16 — Archived Objects Are Not Directly Accessible.** Objects in GLACIER or DEEP_ARCHIVE storage classes cannot be read via get_object. They must first be restored via restore_object, which creates a temporary copy available for a specified number of days. After the temporary copy expires, the object returns to archived-only state.

**R17 — Only One Restore at a Time.** An object version can have only one active restore request. Initiating a new restore while one is in progress returns `RestoreAlreadyInProgress`.

## Dependencies (cross-entity checks)

**D1 — Bucket Existence for Object Operations.** All object operations (put, get, delete, copy, tagging, legal hold, retention) depend on the bucket existing. If the bucket was deleted, the operation fails with `NoSuchBucket`.

**D2 — Bucket Ownership for Policy Setting.** Setting a bucket policy requires the caller to be the bucket owner (simulated: the same account that created the bucket). Cross-account policy setting is not supported.

**D3 — Versioning Dependency for Object Lock.** Object Lock (legal hold, retention) operations are only valid on buckets created with `object_lock_enabled=true`. On other buckets, these operations return `InvalidRequest`.

**D4 — Restore Before Read for Glacier Objects.** `get_object` on a GLACIER or DEEP_ARCHIVE object that has no active restored copy returns `InvalidObjectState`. The agent must check the restore status (via `head_object`) before attempting to read.

**D5 — Ssekms_key_id Dependency on Encryption.** If `server_side_encryption` is `aws:kms`, the `ssekms_key_id` field must reference a valid KMS key ARN. Without it, the operation fails with `InvalidEncryption`.

**D6 — Lifecycle Transition Chain Dependency.** Transition rules must respect the storage class waterfall. A rule cannot transition directly from STANDARD to DEEP_ARCHIVE unless the day count satisfies the minimum requirements for each intermediate class.

**D7 — Copy Source Must Exist.** `copy_object` depends on the source bucket and source key existing. If the source is in GLACIER/DEEP_ARCHIVE and not restored, the copy fails with `InvalidObjectState`.

**D8 — Delete Protection from Object Lock.** If an object has an active retention period (mode + retain_until_date in the future) or legal hold=ON, `delete_object` fails with `AccessDenied`. GOVERNANCE mode can be bypassed with `bypass_governance_retention=true`. COMPLIANCE mode cannot be bypassed regardless of parameters.

**D9 — Object Lock Configuration at Bucket Level.** To set Object Lock on an object, the bucket must have been created with `object_lock_enabled=true`. This field cannot be added to an existing bucket — it is an immutable creation-time choice.

**D10 — Lifecycle Requires Proper Filter.** A lifecycle rule must have at least one filter criterion (prefix, tag, or size). A rule with no filter is invalid and returns `MalformedXML`. An empty prefix ("") is valid and matches all objects.

## Constraints (field-level or structural)

**C1 — Bucket Name Length: 3–63 Characters.** Names shorter than 3 or longer than 63 characters are rejected with `InvalidBucketName`.

**C2 — Bucket Name Characters.** Only lowercase letters (a-z), numbers (0-9), hyphens (-), and periods (.) are allowed. Must start and end with a letter or number. Adjacent periods are not allowed. IP address format (e.g., 192.168.1.1) is not allowed.

**C3 — Object Key Length: 1,024 Bytes Max.** Object keys are limited to 1,024 bytes of UTF-8 encoding. Multi-byte characters count toward this limit accordingly.

**C4 — Object Size Limits.** Single `put_object`: max 5 GB. Multipart upload: max 50 TB. Part size in multipart: min 5 MB (except last part), max 5 GB.

**C5 — Multipart Part Count: 10,000 Max.** A single multipart upload can have at most 10,000 parts. Part numbers 1–10,000.

**C6 — Tags Per Resource: 10 Max.** Both bucket tags and object tags are limited to 10 key-value pairs per resource. Key: max 128 chars. Value: max 256 chars.

**C7 — Lifecycle Rules Per Bucket: 1,000 Max.** The lifecycle configuration on a bucket is limited to 1,000 rules.

**C8 — Bucket Policy Size: 20 KB Max.** The policy document JSON must not exceed 20 KB.

**C9 — CORS Rules: 100 Max.** A CORS configuration can have at most 100 rules.

**C10 — Website Routing Rules: 50 Max.** A website configuration can have at most 50 routing rules.

**C11 — Delete Objects Batch: 1,000 Keys Max.** A single `delete_objects` request can contain at most 1,000 keys.

**C12 — List Objects Limit: 1,000 Keys Per Response.** A single `list_objects` or `list_object_versions` call returns at most 1,000 keys. Pagination is required for larger buckets.

**C13 — Storage Class Transition Minimum Durations.** STANDARD → STANDARD_IA: ≥30 days. STANDARD → INTELLIGENT_TIERING: ≥0 days. STANDARD_IA → GLACIER: ≥30 days. GLACIER → DEEP_ARCHIVE: ≥90 days. Direct STANDARD → GLACIER: ≥90 days. Direct STANDARD → DEEP_ARCHIVE: ≥180 days.

**C14 — Bucket Quota: 100 Buckets Per Account.** An account (simulated agent context) cannot create more than 100 buckets. Attempting to exceed returns `TooManyBuckets`.

**C15 — Multipart Upload Quota: 1,000 Concurrent Per Bucket.** A bucket cannot have more than 1,000 in-progress multipart uploads at once.

**C16 — Object Metadata Size: 2,000 Bytes Max.** The total size of all user-defined metadata key-value pairs (the keys + values as UTF-8 bytes) must not exceed 2,000 bytes.

**C17 — Minimum Storage Duration Charges.** Objects transitioned out of STANDARD_IA or ONEZONE_IA before 30 days, or GLACIER before 90 days, or DEEP_ARCHIVE before 180 days incur an "early deletion fee" (represented as a simulation warning). The environment reports this but does not enforce it as a hard block.

**C18 — Multipart Upload Cleanup.** Multipart uploads that are initiated but never completed or aborted incur storage costs for the uploaded parts (represented as a simulation metric). Lifecycle rules with `AbortIncompleteMultipartUpload` can auto-clean these.

# 8. Reference Data

## Storage Classes
| Name | Description | Min Duration | Retrieval Time |
|---|---|---|---|
| STANDARD | Default, frequent access | None | Milliseconds |
| INTELLIGENT_TIERING | Auto-cost optimization | 30 days | Milliseconds |
| STANDARD_IA | Infrequent access | 30 days | Milliseconds |
| ONEZONE_IA | Single AZ infrequent | 30 days | Milliseconds |
| GLACIER | Archive retrieval | 90 days | 1–5 min (Expedited), 3–5 hr (Standard), 5–12 hr (Bulk) |
| DEEP_ARCHIVE | Long-term archive | 180 days | 12 hr (Standard), 48 hr (Bulk) |

## Supported Regions
| Code | Name |
|---|---|
| us-east-1 | US East (N. Virginia) |
| us-east-2 | US East (Ohio) |
| us-west-1 | US West (N. California) |
| us-west-2 | US West (Oregon) |
| eu-west-1 | Europe (Ireland) |
| eu-west-2 | Europe (London) |
| eu-central-1 | Europe (Frankfurt) |
| ap-southeast-1 | Asia Pacific (Singapore) |
| ap-southeast-2 | Asia Pacific (Sydney) |
| ap-northeast-1 | Asia Pacific (Tokyo) |
| ap-northeast-2 | Asia Pacific (Seoul) |
| sa-east-1 | South America (São Paulo) |

## Pre-populated Buckets (for initial state)
| Bucket Name | Region | Versioning | Notes |
|---|---|---|---|
| logs-bucket-001 | us-east-1 | Enabled | Contains archived log files for lifecycle testing |
| static-assets | us-west-2 | Suspended | Public-read bucket policy for website assets |
| data-archive | eu-west-1 | Unversioned | Contains objects with various storage classes |
| temp-staging | us-east-1 | Unversioned | Empty, intended for test operations |

## Pre-populated Objects (per bucket)

**logs-bucket-001** (us-east-1, versioning=Enabled):
| Key | Size | Storage Class | Versions | Notes |
|---|---|---|---|---|
| system/2024/01/01/app.log | 5 MB | STANDARD | 3 versions (2 noncurrent) | Has varying content |
| system/2024/01/01/web.log | 2 MB | STANDARD_IA | 2 versions | Older version in STANDARD |
| system/2024/01/02/app.log | 3 MB | STANDARD | 1 version | Latest |
| metrics/monthly.csv | 10 MB | GLACIER | 1 version | Archived, not restored |
| backups/daily.2024-01-01.sql | 50 MB | DEEP_ARCHIVE | 1 version | Deep archived |

**static-assets** (us-west-2, versioning=Suspended):
| Key | Size | Storage Class | Notes |
|---|---|---|---|
| index.html | 2 KB | STANDARD | Website index |
| error.html | 1 KB | STANDARD | Error page |
| images/logo.png | 150 KB | STANDARD | Public asset |
| scripts/app.js | 50 KB | STANDARD | JavaScript |

**data-archive** (eu-west-1, unversioned):
| Key | Size | Storage Class | Notes |
|---|---|---|---|
| reports/2023/Q4/summary.pdf | 2 MB | GLACIER | Archived quarterly report |
| reports/2023/Q3/summary.pdf | 2 MB | GLACIER | Archived quarterly report |
| reports/2023/Q2/summary.pdf | 2 MB | DEEP_ARCHIVE | Deep archival |
| backups/full-2023-12-31.tar.gz | 500 MB | STANDARD_IA | Infrequent access |

## Example Bucket Policy Documents
```
# Public read policy for website
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": "*",
    "Action": "s3:GetObject",
    "Resource": "arn:aws:s3:::bucket-name/*"
  }]
}

# Deny non-HTTPS access
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Deny",
    "Principal": "*",
    "Action": "s3:*",
    "Resource": ["arn:aws:s3:::bucket-name", "arn:aws:s3:::bucket-name/*"],
    "Condition": {"Bool": {"aws:SecureTransport": "false"}}
  }]
}

# Bucket owner full control
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"AWS": "arn:aws:iam::ACCOUNT:root"},
    "Action": "s3:*",
    "Resource": ["arn:aws:s3:::bucket-name", "arn:aws:s3:::bucket-name/*"]
  }]
}
```

# 9. Sources

| URL | Contribution |
|---|---|
| https://docs.aws.amazon.com/AmazonS3/latest/API/Welcome.html | S3 API Reference overview — complete list of operations |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_CreateBucket.html | CreateBucket syntax, parameters, errors, bucket naming rules, ACL, Object Ownership |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutObject.html | PutObject headers, encryption options, storage classes, content metadata, versioning behavior |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html | GetObject behavior, versionId handling, SSE-C requirements, error conditions |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_DeleteObjects.html | Multi-object delete, 1,000 key limit, verbose/quiet modes, MFA delete |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_CopyObject.html | CopyObject up to 5 GB, metadata/tag directives, SSE constraints |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_CreateMultipartUpload.html | Multipart upload initiation, upload_id, permissions |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_CompleteMultipartUpload.html | Completing multipart uploads, part list requirements |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutBucketVersioning.html | Versioning states (Enabled/Suspended), MFA Delete, propagation delay |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutBucketLifecycleConfiguration.html | Lifecycle rules structure, transitions, expiration, filters, up to 1,000 rules |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutBucketPolicy.html | Bucket policy syntax, permissions, self-lock prevention |
| https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutBucketWebsite.html | Static website configuration, index/error doc, redirect rules (max 50) |
| https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucketnamingrules.html | Bucket naming rules, length 3-63, allowed characters, reserved prefixes/suffixes |
| https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-keys.html | Object key naming guidelines, 1,024 byte limit, safe characters |
| https://docs.aws.amazon.com/AmazonS3/latest/userguide/lifecycle-transition-general-considerations.html | Transition waterfall, minimum 30 days before IA, 90 days before GLACIER, 180 before DEEP_ARCHIVE |
| https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html | Object Lock retention modes (GOVERNANCE/COMPLIANCE), legal hold, WORM model |
| https://docs.aws.amazon.com/AmazonS3/latest/userguide/example-bucket-policies.html | Bucket policy examples: public read, HTTPS enforcement, tag-based access, folder-level permissions |
| https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html | Four Block Public Access settings and their interaction |
| https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage-class-intro.html | Storage class comparison table, minimum durations, use cases |
| https://docs.aws.amazon.com/AmazonS3/latest/userguide/restoring-objects.html | RestoreObject workflow, tiers (Expedited/Standard/Bulk), days parameter |
| https://docs.aws.amazon.com/AmazonS3/latest/userguide/BucketRestrictions.html | Bucket quotas (default 100, up to 10,000), limitations |