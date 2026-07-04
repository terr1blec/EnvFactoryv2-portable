"""
DNS Manager Environment — modeled on AWS Route 53.
Full implementation with renamed parameters to avoid @tool decorator keyword conflicts.
"""

import re
import ipaddress
import uuid
import time
import random
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field, field_validator
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VALID_RECORD_TYPES = [
    "A", "AAAA", "CAA", "CNAME", "DS", "HTTPS", "MX", "NAPTR",
    "NS", "PTR", "SOA", "SPF", "SRV", "SSHFP", "SVCB", "TLSA", "TXT"
]
VALID_HEALTH_CHECK_TYPES = [
    "HTTP", "HTTPS", "HTTP_STR_MATCH", "HTTPS_STR_MATCH",
    "TCP", "CLOUDWATCH_METRIC", "CALCULATED"
]
VALID_ROUTING_POLICIES = [
    "simple", "weighted", "failover", "geolocation",
    "latency", "multivalue", "ip_based", "geoproximity"
]
VALID_CONTINENT_CODES = ["AF", "AN", "AS", "EU", "NA", "OC", "SA"]
VALID_HEALTH_STATUS = ["Healthy", "Unhealthy", "LastKnownStatus"]
ZONE_ID_PATTERN = re.compile(r"^Z[0-9A-Z]{13}$")
VPC_ID_PATTERN = re.compile(r"^vpc-[0-9a-f]{8}$")

MAX_HEALTH_CHECKS = 200
MAX_CIDR_COLLECTIONS = 5
MAX_CIDR_BLOCKS_PER_COLLECTION = 1000
MAX_KSKS_PER_ZONE = 2
MAX_VPCS_PER_ZONE = 300
MAX_RECORDS_PER_BATCH = 1000
MAX_CHARS_PER_BATCH = 32000
ACCOUNT_THROTTLE_RPS = 5
HC_CREATE_COOLDOWN_SEC = 2

# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class HostedZone(BaseModel):
    hosted_zone_id: str = Field(default="")
    domain_name: str = Field(..., alias="domain_name")
    caller_reference: str = Field(...)
    description: str = Field(default="")
    is_private: bool = Field(default=False)
    vpc_id: Optional[str] = Field(default=None)
    rrs_count: int = Field(default=0, ge=2)
    zone_state: str = Field(default="pending")
    dnssec_enabled: bool = Field(default=False)
    name_servers: List[str] = Field(default=[])
    created_at: str = Field(default="")

    @field_validator("domain_name")
    @classmethod
    def validate_domain_name(cls, v):
        if not v.endswith("."):
            v += "."
        for label in v.rstrip(".").split("."):
            if len(label) > 63:
                raise ValueError("Label exceeds 63 characters")
        if len(v.rstrip(".")) > 253:
            raise ValueError("FQDN exceeds 253 characters")
        return v

    @field_validator("description")
    @classmethod
    def validate_description(cls, v):
        if len(v) > 256:
            raise ValueError("Description exceeds 256 characters")
        return v


class RRS(BaseModel):
    record_set_id: str = Field(default="")
    zone_id: str = Field(...)
    record_name: str = Field(...)
    record_type: str = Field(...)
    ttl: int = Field(default=300, ge=0, le=2147483647)
    values: List[str] = Field(default=[])
    set_identifier: Optional[str] = Field(default=None)
    routing_policy: str = Field(default="simple")
    weight: Optional[int] = Field(default=None, ge=0, le=255)
    failover_mode: Optional[str] = Field(default=None)
    geo_continent: Optional[str] = Field(default=None)
    geo_country: Optional[str] = Field(default=None)
    geo_subdivision: Optional[str] = Field(default=None)
    geo_region: Optional[str] = Field(default=None)
    geo_bias: Optional[int] = Field(default=None, ge=-99, le=99)
    geo_coordinates: Optional[str] = Field(default=None)
    cidr_collection_id: Optional[str] = Field(default=None)
    cidr_location_name: Optional[str] = Field(default=None)
    is_alias: bool = Field(default=False)
    alias_target_zone_id: Optional[str] = Field(default=None)
    alias_target_dns_name: Optional[str] = Field(default=None)
    evaluate_target_health: bool = Field(default=False)
    multi_value_answer: bool = Field(default=False)
    hc_ref_id: Optional[str] = Field(default=None)
    created_at: str = Field(default="")

    @field_validator("record_name")
    @classmethod
    def validate_record_name(cls, v):
        if not v.endswith("."):
            v += "."
        for label in v.rstrip(".").split("."):
            if len(label) > 63:
                raise ValueError("Label exceeds 63 characters")
        if len(v.rstrip(".")) > 253:
            raise ValueError("FQDN exceeds 253 characters")
        return v

    @field_validator("record_type")
    @classmethod
    def validate_record_type(cls, v):
        if v not in VALID_RECORD_TYPES:
            raise ValueError(f"Invalid type '{v}'")
        return v

    @field_validator("routing_policy")
    @classmethod
    def validate_routing_policy(cls, v):
        if v not in VALID_ROUTING_POLICIES:
            raise ValueError(f"Invalid policy '{v}'")
        return v

    @field_validator("failover_mode")
    @classmethod
    def validate_failover_mode(cls, v):
        if v is not None and v not in ("PRIMARY", "SECONDARY"):
            raise ValueError("Must be PRIMARY/SECONDARY")
        return v


class HealthCheck(BaseModel):
    check_id: str = Field(default="")
    caller_reference: str = Field(...)
    check_type: str = Field(...)
    ip_address: Optional[str] = Field(default=None)
    fqdn: Optional[str] = Field(default=None)
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    resource_path: str = Field(default="/")
    search_string: Optional[str] = Field(default=None)
    request_interval: int = Field(default=30)
    failure_threshold: int = Field(default=3, ge=1, le=10)
    measure_latency: bool = Field(default=False)
    inverted: bool = Field(default=False)
    disabled: bool = Field(default=False)
    enable_sni: bool = Field(default=True)
    regions: List[str] = Field(default=[])
    insufficient_data_health_status: str = Field(default="LastKnownStatus")
    health_threshold: Optional[int] = Field(default=None, ge=1, le=255)
    child_checks: List[str] = Field(default=[])
    cw_alarm_name: Optional[str] = Field(default=None)
    cw_alarm_region: Optional[str] = Field(default=None)
    version: int = Field(default=1, ge=1)
    created_at: str = Field(default="")

    @field_validator("check_type")
    @classmethod
    def validate_check_type(cls, v):
        if v not in VALID_HEALTH_CHECK_TYPES:
            raise ValueError(f"Invalid type '{v}'")
        return v

    @field_validator("resource_path")
    @classmethod
    def validate_resource_path(cls, v):
        if v and not v.startswith("/"):
            raise ValueError("Must start with /")
        if len(v) > 255:
            raise ValueError("Max 255 characters")
        return v

    @field_validator("request_interval")
    @classmethod
    def validate_request_interval(cls, v):
        if v not in (10, 30):
            raise ValueError("Must be 10 or 30")
        return v

    @field_validator("insufficient_data_health_status")
    @classmethod
    def validate_insufficient_status(cls, v):
        if v not in VALID_HEALTH_STATUS:
            raise ValueError(f"Bad status '{v}'")
        return v

    @field_validator("caller_reference")
    @classmethod
    def validate_caller_reference(cls, v):
        if len(v) < 1 or len(v) > 64:
            raise ValueError("Must be 1-64 characters")
        return v

    @field_validator("regions")
    @classmethod
    def validate_regions(cls, v):
        if len(v) > 8:
            raise ValueError("Max 8 regions")
        return v


class KSK(BaseModel):
    ksk_id: str = Field(default="")
    zone_id: str = Field(...)
    ksk_name: str = Field(...)
    ksk_status: str = Field(default="active")
    key_algorithm: int = Field(default=13)
    created_at: str = Field(default="")

    @field_validator("ksk_name")
    @classmethod
    def validate_ksk_name(cls, v):
        if len(v) < 3 or len(v) > 128:
            raise ValueError("Must be 3-128 characters")
        if not re.match(r"^[a-zA-Z0-9\-]+$", v):
            raise ValueError("Alphanumeric and hyphens only")
        return v

    @field_validator("key_algorithm")
    @classmethod
    def validate_key_algorithm(cls, v):
        if v not in (8, 13):
            raise ValueError("Must be 8 or 13")
        return v

    @field_validator("ksk_status")
    @classmethod
    def validate_ksk_status(cls, v):
        allowed = {"active", "inactive", "action_needed", "internal_failure"}
        if v not in allowed:
            raise ValueError(f"Bad status '{v}'")
        return v


class CidrCollection(BaseModel):
    coll_id: str = Field(default="")
    coll_name: str = Field(...)
    created_at: str = Field(default="")

    @field_validator("coll_name")
    @classmethod
    def validate_coll_name(cls, v):
        if len(v) < 1 or len(v) > 64:
            raise ValueError("Must be 1-64 characters")
        return v


class CidrBlock(BaseModel):
    block_id: str = Field(default="")
    coll_id: str = Field(...)
    location_name: str = Field(...)
    cidr: str = Field(...)

    @field_validator("cidr")
    @classmethod
    def validate_cidr(cls, v):
        try:
            ipaddress.IPv4Network(v, strict=False)
        except ValueError as e:
            raise ValueError(f"Bad CIDR: {e}")
        return v

    @field_validator("location_name")
    @classmethod
    def validate_location_name(cls, v):
        if len(v) < 1 or len(v) > 64:
            raise ValueError("Must be 1-64 characters")
        return v


class DelegationSet(BaseModel):
    ds_id: str = Field(default="")
    caller_reference: str = Field(...)
    name_servers: List[str] = Field(default=[])
    associated_zones: int = Field(default=0, ge=0)
    created_at: str = Field(default="")


class ChangeInfo(BaseModel):
    change_id: str = Field(default="")
    status: str = Field(default="pending")
    description: str = Field(default="")
    submitted_at: str = Field(default="")


class Scenario(BaseModel):
    current_time: str = Field(default="2024-01-01T00:00:00Z")
    hosted_zones: Dict[str, HostedZone] = Field(default={})
    record_sets: Dict[str, RRS] = Field(default={})
    health_checks: Dict[str, HealthCheck] = Field(default={})
    key_signing_keys: Dict[str, KSK] = Field(default={})
    cidr_collections: Dict[str, CidrCollection] = Field(default={})
    cidr_blocks: Dict[str, CidrBlock] = Field(default={})
    delegation_sets: Dict[str, DelegationSet] = Field(default={})
    changes: Dict[str, ChangeInfo] = Field(default={})
    last_hc_create_time: float = Field(default=0.0)
    api_request_times: List[float] = Field(default=[])
    zone_change_in_progress: Dict[str, str] = Field(default={})
    zone_caller_refs: Dict[str, str] = Field(default={})
    hc_caller_refs: Dict[str, str] = Field(default={})
    ds_caller_refs: Dict[str, str] = Field(default={})


DATABASE_SCHEMA = [
    HostedZone, RRS, HealthCheck, KSK,
    CidrCollection, CidrBlock, DelegationSet,
    ChangeInfo, Scenario
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _gid(prefix=""):
    return prefix + uuid.uuid4().hex[:16]


def _generate_zone_id():
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return "Z" + "".join(random.choice(chars) for _ in range(13))


def _generate_hc_id():
    return uuid.uuid4().hex[:16]


def _generate_change_id():
    return "/change/C" + uuid.uuid4().hex[:13].upper()


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_zone_apex(rec_name, zone_name):
    return rec_name.lower().rstrip(".") == zone_name.lower().rstrip(".")


def _check_throttle(cfg):
    now = time.time()
    cutoff = now - 1.0
    cfg.api_request_times = [t for t in cfg.api_request_times if t > cutoff]
    if len(cfg.api_request_times) >= ACCOUNT_THROTTLE_RPS:
        raise RuntimeError("ThrottlingException: Rate exceeded.")
    cfg.api_request_times.append(now)


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class DnsManager:
    """A DNS management environment modeled on AWS Route 53."""

    def __init__(self, config: dict):
        self.config = Scenario(**config)

    # ---- internal helpers ----

    def _get_zone(self, zone_id):
        z = self.config.hosted_zones.get(zone_id)
        if z is None:
            raise RuntimeError(f"NoSuchHostedZone: '{zone_id}' not found")
        return z

    def _get_hc(self, check_id):
        h = self.config.health_checks.get(check_id)
        if h is None:
            raise RuntimeError(f"NoSuchHealthCheck: '{check_id}' not found")
        return h

    def _get_coll(self, coll_id):
        c = self.config.cidr_collections.get(coll_id)
        if c is None:
            raise RuntimeError(f"NoSuchCidrCollection: '{coll_id}' not found")
        return c

    def _get_ds(self, ds_id):
        d = self.config.delegation_sets.get(ds_id)
        if d is None:
            raise RuntimeError(f"NoSuchDelegationSet: '{ds_id}' not found")
        return d

    def _records_in_zone(self, zone_id):
        return [r for r in self.config.record_sets.values() if r.zone_id == zone_id]

    def _auto_records(self, zone_id):
        return [r for r in self._records_in_zone(zone_id) if r.record_type in ("NS", "SOA")]

    def _user_records(self, zone_id):
        return [r for r in self._records_in_zone(zone_id) if r.record_type not in ("NS", "SOA")]

    def _records_by_name_type(self, zone_id, rec_name, rec_type):
        nl = rec_name.lower()
        return [r for r in self._records_in_zone(zone_id) if r.record_name.lower() == nl and r.record_type == rec_type]

    def _validate_record_values(self, rec_type, values):
        """Validate record values for all 17 DNS types."""
        if rec_type == "A":
            for v in values:
                try:
                    ipaddress.IPv4Address(v)
                except:
                    raise RuntimeError(f"InvalidChangeBatch: '{v}' not valid IPv4")
        elif rec_type == "AAAA":
            for v in values:
                try:
                    ipaddress.IPv6Address(v)
                except:
                    raise RuntimeError(f"InvalidChangeBatch: '{v}' not valid IPv6")
        elif rec_type == "MX":
            for v in values:
                parts = v.strip().split()
                if len(parts) < 2:
                    raise RuntimeError("MX needs priority + hostname")
                try:
                    pri = int(parts[0])
                    if pri < 0 or pri > 65535:
                        raise RuntimeError("MX priority 0-65535")
                except:
                    raise RuntimeError("Invalid MX priority")
        elif rec_type == "SRV":
            for v in values:
                parts = v.strip().split()
                if len(parts) < 4:
                    raise RuntimeError("SRV needs priority, weight, port, hostname")
                try:
                    p, w, po = int(parts[0]), int(parts[1]), int(parts[2])
                    if p < 0 or p > 65535:
                        raise RuntimeError("SRV priority 0-65535")
                    if w < 0 or w > 65535:
                        raise RuntimeError("SRV weight 0-65535")
                    if po < 0 or po > 65535:
                        raise RuntimeError("SRV port 0-65535")
                except:
                    raise RuntimeError("SRV bad numeric fields")
        elif rec_type == "TXT":
            total = 0
            for v in values:
                if len(v) > 255:
                    raise RuntimeError("TXT value > 255 chars")
                total += len(v)
            if total > 4000:
                raise RuntimeError("Total TXT chars > 4000")
        elif rec_type == "CAA":
            for v in values:
                parts = v.strip().split(maxsplit=2)
                if len(parts) < 3:
                    raise RuntimeError("CAA needs flags, tag, value")
                try:
                    f = int(parts[0])
                    if f not in (0, 128):
                        raise RuntimeError("CAA flags must be 0 or 128")
                except:
                    raise RuntimeError("CAA flags must be 0 or 128")
                if parts[1] not in ("issue", "issuewild", "iodef"):
                    raise RuntimeError(f"Invalid CAA tag '{parts[1]}'")
                if not (parts[2].startswith('"') and parts[2].endswith('"')):
                    raise RuntimeError("CAA value must be quoted")
        elif rec_type == "NS":
            for v in values:
                v2 = v if v.endswith(".") else v + "."
                for label in v2.rstrip(".").split("."):
                    if len(label) > 63:
                        raise RuntimeError("NS label > 63 chars")
                if len(v2.rstrip(".")) > 253:
                    raise RuntimeError("NS value > 253 chars")
        elif rec_type == "SOA":
            for v in values:
                parts = v.strip().split()
                if len(parts) < 7:
                    raise RuntimeError(f"SOA needs 7+ fields, got {len(parts)}")
                try:
                    for i in range(2, 7):
                        int(parts[i])
                except:
                    raise RuntimeError("SOA bad numeric fields")
        elif rec_type == "PTR":
            for v in values:
                v2 = v if v.endswith(".") else v + "."
                for label in v2.rstrip(".").split("."):
                    if len(label) > 63:
                        raise RuntimeError("PTR label > 63 chars")
        elif rec_type == "SPF":
            total = 0
            for v in values:
                if len(v) > 255:
                    raise RuntimeError("SPF value > 255 chars")
                total += len(v)
            if total > 4000:
                raise RuntimeError("Total SPF chars > 4000")
        elif rec_type == "CNAME":
            for v in values:
                v2 = v if v.endswith(".") else v + "."
                for label in v2.rstrip(".").split("."):
                    if len(label) > 63:
                        raise RuntimeError("CNAME label > 63 chars")
                if len(v2.rstrip(".")) > 253:
                    raise RuntimeError("CNAME target > 253 chars")
        elif rec_type == "DS":
            for v in values:
                parts = v.strip().split()
                if len(parts) < 4:
                    raise RuntimeError("DS needs key-tag, algorithm, digest-type, digest")
                try:
                    kt, al, dt = int(parts[0]), int(parts[1]), int(parts[2])
                    if kt < 0 or kt > 65535:
                        raise RuntimeError("DS key-tag 0-65535")
                    if al < 0 or al > 255:
                        raise RuntimeError("DS algorithm 0-255")
                    if dt < 0 or dt > 255:
                        raise RuntimeError("DS digest-type 0-255")
                except:
                    raise RuntimeError("DS bad numeric fields")
                if not re.match(r'^[0-9a-fA-F]+$', parts[3]):
                    raise RuntimeError("DS digest must be hex")
        elif rec_type == "HTTPS":
            for v in values:
                parts = v.strip().split()
                if len(parts) < 1:
                    raise RuntimeError("HTTPS value required")
                try:
                    sp = int(parts[0])
                    if sp < 0 or sp > 65535:
                        raise RuntimeError("HTTPS svc-priority 0-65535")
                except:
                    raise RuntimeError("HTTPS bad svc-priority")
        elif rec_type == "SSHFP":
            for v in values:
                parts = v.strip().split()
                if len(parts) < 3:
                    raise RuntimeError("SSHFP needs algorithm, fp-type, fingerprint")
                try:
                    al, ft = int(parts[0]), int(parts[1])
                    if al < 0 or al > 255:
                        raise RuntimeError("SSHFP algorithm 0-255")
                    if ft < 0 or ft > 255:
                        raise RuntimeError("SSHFP fp-type 0-255")
                except:
                    raise RuntimeError("SSHFP bad numeric fields")
                if not re.match(r'^[0-9a-fA-F]+$', parts[2]):
                    raise RuntimeError("SSHFP fingerprint must be hex")
        elif rec_type == "TLSA":
            for v in values:
                parts = v.strip().split()
                if len(parts) < 4:
                    raise RuntimeError("TLSA needs usage, selector, mtype, data")
                try:
                    u, s, m = int(parts[0]), int(parts[1]), int(parts[2])
                    if u < 0 or u > 255:
                        raise RuntimeError("TLSA usage 0-255")
                    if s < 0 or s > 255:
                        raise RuntimeError("TLSA selector 0-255")
                    if m < 0 or m > 255:
                        raise RuntimeError("TLSA mtype 0-255")
                except:
                    raise RuntimeError("TLSA bad numeric fields")
        elif rec_type == "NAPTR":
            for v in values:
                parts = v.strip().split()
                if len(parts) < 6:
                    raise RuntimeError("NAPTR needs 6+ fields")
                try:
                    o, pr = int(parts[0]), int(parts[1])
                    if o < 0 or o > 65535:
                        raise RuntimeError("NAPTR order 0-65535")
                    if pr < 0 or pr > 65535:
                        raise RuntimeError("NAPTR preference 0-65535")
                except:
                    raise RuntimeError("NAPTR bad numeric fields")
        elif rec_type == "SVCB":
            for v in values:
                parts = v.strip().split()
                if len(parts) < 1:
                    raise RuntimeError("SVCB value required")
                try:
                    sp = int(parts[0])
                    if sp < 0 or sp > 65535:
                        raise RuntimeError("SVCB svc-priority 0-65535")
                except:
                    raise RuntimeError("SVCB bad svc-priority")
        for v in values:
            if not v.strip():
                raise RuntimeError(f"Empty value for {rec_type}")

    def _validate_routing_policy(self, rec, rants, pending=None, deleting=None):
        rp = rec.routing_policy
        deleting = deleting or set()
        if rp != "simple" and not rec.set_identifier:
            raise RuntimeError(f"SetIdentifier required for {rp}")
        if rp != "simple" and rec.set_identifier:
            for e in rants:
                if e.record_set_id == rec.record_set_id or e.record_set_id in deleting:
                    continue
                if e.set_identifier == rec.set_identifier:
                    raise RuntimeError(f"SetIdentifier '{rec.set_identifier}' in use")
            if pending:
                for a, s, r in pending:
                    if r.record_set_id == rec.record_set_id or r.record_set_id in deleting:
                        continue
                    if r.record_name.lower() == rec.record_name.lower() and r.record_type == rec.record_type and r.set_identifier == rec.set_identifier:
                        raise RuntimeError(f"SetIdentifier '{rec.set_identifier}' in same batch")
        if rp == "weighted" and rec.weight is None:
            raise RuntimeError("Weight required for weighted")
        if rp == "failover" and rec.failover_mode not in ("PRIMARY", "SECONDARY"):
            raise RuntimeError("failover_mode must be PRIMARY/SECONDARY")
        if rp == "geolocation":
            if rec.geo_continent and rec.geo_continent not in VALID_CONTINENT_CODES:
                raise RuntimeError(f"Invalid continent '{rec.geo_continent}'")
            if rec.geo_country and len(rec.geo_country) != 2:
                raise RuntimeError("geo_country must be 2-letter code")
            for e in rants:
                if e.record_set_id == rec.record_set_id or e.routing_policy != "geolocation":
                    continue
                if self._geo_overlaps(rec, e):
                    raise RuntimeError(f"Geolocation overlaps with '{e.set_identifier}'")
            if pending:
                for a, s, r in pending:
                    if r.record_set_id == rec.record_set_id or r.routing_policy != "geolocation":
                        continue
                    if self._geo_overlaps(rec, r):
                        raise RuntimeError(f"Geolocation overlaps with batch '{r.set_identifier}'")
        if rp == "latency" and not rec.geo_region:
            raise RuntimeError("geo_region required for latency")
        if rp == "ip_based":
            if not rec.cidr_collection_id or not rec.cidr_location_name:
                raise RuntimeError("cidr_collection_id and cidr_location_name required")
            if not self.config.cidr_collections.get(rec.cidr_collection_id):
                raise RuntimeError(f"CIDR collection '{rec.cidr_collection_id}' not found")
            if not any(
                b.coll_id == rec.cidr_collection_id and b.location_name == rec.cidr_location_name
                for b in self.config.cidr_blocks.values()
            ):
                raise RuntimeError(f"No CIDR blocks for location '{rec.cidr_location_name}'")
        if rp == "multivalue" and not rec.multi_value_answer:
            rec.multi_value_answer = True

    def _geo_overlaps(self, a, b):
        """Check geolocation overlap."""
        def contains(outer, inner):
            if not outer.geo_continent and not outer.geo_country and not outer.geo_subdivision:
                return False
            if not inner.geo_continent and not inner.geo_country and not inner.geo_subdivision:
                return False
            if outer.geo_continent and inner.geo_continent and outer.geo_continent != inner.geo_continent:
                return False
            if outer.geo_continent and not outer.geo_country and not outer.geo_subdivision:
                return inner.geo_continent == outer.geo_continent
            if outer.geo_country and not outer.geo_subdivision:
                return inner.geo_continent == outer.geo_continent and inner.geo_country == outer.geo_country
            if outer.geo_subdivision:
                return inner.geo_continent == outer.geo_continent and inner.geo_country == outer.geo_country and inner.geo_subdivision == outer.geo_subdivision
            return False
        if contains(a, b) or contains(b, a):
            return True
        return a.geo_continent == b.geo_continent and a.geo_country == b.geo_country and a.geo_subdivision == b.geo_subdivision

    def _validate_cname(self, rec, zone, records_at_name, pending=None, deleting=None):
        deleting = deleting or set()
        rname = rec.record_name.lower()
        if rec.record_type == "CNAME" and _is_zone_apex(rec.record_name, zone.domain_name):
            raise RuntimeError("CNAME cannot be at zone apex")
        all_at = [r for r in records_at_name if r.record_set_id not in deleting]
        if pending:
            for a, s, r in pending:
                if r.record_set_id in deleting or r.record_set_id == rec.record_set_id:
                    continue
                if r.record_name.lower() == rname:
                    all_at.append(r)
        if rec.record_type == "CNAME":
            non_cname = [r for r in all_at if r.record_type != "CNAME"]
            if non_cname:
                raise RuntimeError(
                    f"CNAME conflicts with {', '.join(set(r.record_type for r in non_cname))}"
                )
        else:
            cnames = [r for r in all_at if r.record_type == "CNAME"]
            if cnames:
                raise RuntimeError(f"CNAME exists at '{rname}', cannot create '{rec.record_type}'")

    def _validate_alias_apex(self, rec, zone):
        if rec.is_alias and _is_zone_apex(rec.record_name, zone.domain_name) and not rec.alias_target_zone_id:
            raise RuntimeError("Alias at apex needs alias_target_zone_id")

    def _validate_hc_ref(self, hc_ref_id, rec):
        if hc_ref_id is not None:
            if hc_ref_id not in self.config.health_checks:
                raise RuntimeError(f"Health check '{hc_ref_id}' not found")
            if rec.routing_policy == "simple":
                raise RuntimeError("Health check only for non-simple routing")

    def _create_change(self, description=""):
        ch = ChangeInfo(
            change_id=_generate_change_id(),
            status="pending",
            description=description,
            submitted_at=_now()
        )
        self.config.changes[ch.change_id] = ch
        return ch

    def _set_zone_pending(self, zone_id, change_id):
        self.config.zone_change_in_progress[zone_id] = change_id
        if zone_id in self.config.hosted_zones:
            self.config.hosted_zones[zone_id].zone_state = "pending"

    def _clear_zone_pending(self, zone_id):
        self.config.zone_change_in_progress.pop(zone_id, None)

    def _detect_circular_dep(self, hc_id, child_ids, visited=None):
        if visited is None:
            visited = set()
        if hc_id in visited:
            raise RuntimeError("Circular dependency in CALCULATED health checks")
        visited.add(hc_id)
        for cid in child_ids:
            h = self.config.health_checks.get(cid)
            if h and h.check_type == "CALCULATED":
                self._detect_circular_dep(cid, h.child_checks, visited)

    def _auto_complete(self):
        for cid, c in list(self.config.changes.items()):
            if c.status == "pending":
                c.status = "insync"
                for zid, chid in list(self.config.zone_change_in_progress.items()):
                    if chid == cid:
                        self._clear_zone_pending(zid)
                        if zid in self.config.hosted_zones:
                            self.config.hosted_zones[zid].zone_state = "insync"

    # ------------------------------------------------------------------
    # TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_hosted_zone(
        self,
        domain_name: str,
        caller_reference: str,
        description: str = "",
        is_private: bool = False,
        vpc_id: Optional[str] = None,
        delegation_set_id: Optional[str] = None,
    ) -> dict:
        """Creates a hosted zone.

        Args:
            domain_name: Domain name, e.g. example.com.
            caller_reference: Unique idempotency token.
            description: Optional description.
            is_private: Whether private hosted zone.
            vpc_id: VPC ID for private zones.
            delegation_set_id: Optional delegation set.

        Returns:
            Dictionary with hosted_zone, change_info, name_servers.
        """
        _check_throttle(self.config)
        if caller_reference in self.config.zone_caller_refs:
            raise RuntimeError(
                f"HostedZoneAlreadyExists: caller_reference '{caller_reference}' used"
            )
        if not domain_name.endswith("."):
            domain_name += "."
        if is_private and not vpc_id:
            raise RuntimeError("VPC ID required for private zone")
        if vpc_id and not VPC_ID_PATTERN.match(vpc_id):
            raise RuntimeError("Invalid VPC ID format")
        if delegation_set_id is not None:
            ds = self._get_ds(delegation_set_id)
            if ds.associated_zones >= 100:
                raise RuntimeError("Delegation set at 100 zone limit")
        if is_private and vpc_id:
            for ez in self.config.hosted_zones.values():
                if ez.is_private and ez.vpc_id == vpc_id and ez.domain_name.lower() == domain_name.lower():
                    raise RuntimeError(f"VPC '{vpc_id}' already used for same domain")
        zone_id = _generate_zone_id()
        while zone_id in self.config.hosted_zones:
            zone_id = _generate_zone_id()
        name_servers = []
        if delegation_set_id:
            name_servers = self.config.delegation_sets[delegation_set_id].name_servers
        elif not is_private:
            name_servers = [
                "ns-768.awsdns-32.net",
                "ns-1568.awsdns-03.co.uk",
                "ns-123.awsdns-15.com",
                "ns-456.awsdns-57.org",
            ]
        now = _now()
        zone = HostedZone(
            hosted_zone_id=zone_id,
            domain_name=domain_name,
            caller_reference=caller_reference,
            description=description[:256] if description else "",
            is_private=is_private,
            vpc_id=vpc_id if is_private else None,
            rrs_count=2,
            zone_state="pending",
            dnssec_enabled=False,
            name_servers=name_servers,
            created_at=now,
        )
        self.config.hosted_zones[zone_id] = zone
        self.config.zone_caller_refs[caller_reference] = zone_id
        if delegation_set_id is not None:
            self.config.delegation_sets[delegation_set_id].associated_zones += 1
        ns_rid = _gid("rrs-")
        self.config.record_sets[ns_rid] = RRS(
            record_set_id=ns_rid,
            zone_id=zone_id,
            record_name=domain_name,
            record_type="NS",
            ttl=172800,
            values=name_servers,
            routing_policy="simple",
            created_at=now,
        )
        soa_rid = _gid("rrs-")
        primary_ns = name_servers[0] if name_servers else f"ns-1.{domain_name}"
        self.config.record_sets[soa_rid] = RRS(
            record_set_id=soa_rid,
            zone_id=zone_id,
            record_name=domain_name,
            record_type="SOA",
            ttl=900,
            values=[f"{primary_ns} awsdns-hostmaster.amazon.com. 1 7200 900 1209600 86400"],
            routing_policy="simple",
            created_at=now,
        )
        change = ChangeInfo(
            change_id=_generate_change_id(),
            status="pending",
            description=f"Created {domain_name}",
            submitted_at=now,
        )
        self.config.changes[change.change_id] = change
        self._set_zone_pending(zone_id, change.change_id)
        return {
            "hosted_zone": zone.model_dump(),
            "change_info": change.model_dump(),
            "name_servers": name_servers,
        }

    @tool
    def delete_hosted_zone(self, zone_id: str) -> dict:
        """Deletes a hosted zone.

        Args:
            zone_id: The ID of the hosted zone to delete.

        Returns:
            Dictionary with change_info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        zone = self._get_zone(zone_id)
        if self._user_records(zone_id):
            raise RuntimeError(f"HostedZoneNotEmpty: zone has user records")
        for r in self._auto_records(zone_id):
            self.config.record_sets.pop(r.record_set_id, None)
        for k in [k for k in self.config.key_signing_keys.values() if k.zone_id == zone_id]:
            self.config.key_signing_keys.pop(k.ksk_id, None)
        self.config.hosted_zones.pop(zone_id, None)
        self.config.zone_caller_refs.pop(zone.caller_reference, None)
        ch = ChangeInfo(
            change_id=_generate_change_id(),
            status="insync",
            description=f"Deleted {zone.domain_name}",
            submitted_at=_now(),
        )
        self.config.changes[ch.change_id] = ch
        return {"change_info": ch.model_dump()}

    @tool
    def get_hosted_zone(self, zone_id: str) -> dict:
        """Retrieves full details of a hosted zone.

        Args:
            zone_id: The ID of the hosted zone to retrieve.

        Returns:
            Dictionary with hosted_zone details.
        """
        _check_throttle(self.config)
        self._auto_complete()
        return {"hosted_zone": self._get_zone(zone_id).model_dump()}

    @tool
    def list_hosted_zones(self, max_items: int = 100, marker: Optional[str] = None) -> dict:
        """Lists hosted zones.

        Args:
            max_items: Maximum zones to return.
            marker: Pagination marker.

        Returns:
            Dictionary with hosted_zones and pagination info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        all_zones = sorted(self.config.hosted_zones.values(), key=lambda z: z.hosted_zone_id)
        si = 0
        if marker:
            for i, z in enumerate(all_zones):
                if z.hosted_zone_id == marker:
                    si = i + 1
                    break
        sel = all_zones[si: si + max_items]
        truncated = (si + max_items) < len(all_zones)
        return {
            "hosted_zones": [z.model_dump() for z in sel],
            "is_truncated": truncated,
            "marker": marker,
            "next_marker": sel[-1].hosted_zone_id if truncated else None,
            "max_items": max_items,
        }

    @tool
    def change_resource_record_sets(
        self,
        zone_id: str,
        changes: List[dict],
        description: str = "",
    ) -> dict:
        """Submits a transactional batch of changes.

        Args:
            zone_id: The ID of the hosted zone.
            changes: List of change objects.
            description: Optional comment.

        Returns:
            Dictionary with change_info.
        """
        _check_throttle(self.config)
        zone = self._get_zone(zone_id)
        self._auto_complete()
        if zone.zone_state != "insync":
            raise RuntimeError(
                f"PriorRequestNotComplete: Zone '{zone_id}' in '{zone.zone_state}' state"
            )
        # Batch size limits
        total_elements = 0
        total_chars = 0
        for cs in changes:
            action = cs.get("action", "CREATE")
            vals = cs.get("record_set", {}).get("values", [])
            mult = 2 if action == "UPSERT" else 1
            total_elements += len(vals) * mult
            for v in vals:
                total_chars += len(v) * mult
        if total_elements > MAX_RECORDS_PER_BATCH:
            raise RuntimeError(
                f"Batch exceeds {MAX_RECORDS_PER_BATCH} elements (got {total_elements})"
            )
        if total_chars > MAX_CHARS_PER_BATCH:
            raise RuntimeError(
                f"Batch exceeds {MAX_CHARS_PER_BATCH} chars (got {total_chars})"
            )
        # Collect deleting IDs
        deleting = set()
        for cs in changes:
            if cs.get("action", "CREATE").upper() == "DELETE":
                nm = cs.get("record_set", {}).get("name", "")
                if not nm.endswith("."):
                    nm += "."
                rt = cs.get("record_set", {}).get("type", "")
                si = cs.get("record_set", {}).get("set_identifier")
                tg = self._records_by_name_type(zone_id, nm, rt)
                if si:
                    tg = [t for t in tg if t.set_identifier == si]
                for t in tg:
                    deleting.add(t.record_set_id)
        valid = []
        for cs in changes:
            action = cs.get("action", "CREATE").upper()
            if action not in ("CREATE", "DELETE", "UPSERT"):
                raise RuntimeError(f"Invalid action '{action}'")
            rs = cs.get("record_set", {})
            nm = rs.get("name", "")
            rt = rs.get("type", "")
            vals = rs.get("values", [])
            si = rs.get("set_identifier")
            rp = rs.get("routing_policy", "simple")
            if not nm.endswith("."):
                nm += "."
                rs["name"] = nm
            records_at_name = [
                r for r in self._records_in_zone(zone_id) if r.record_name.lower() == nm.lower()
            ]
            records_at_name_type = [r for r in records_at_name if r.record_type == rt]

            if action in ("CREATE", "UPSERT"):
                if rt not in VALID_RECORD_TYPES:
                    raise RuntimeError(f"Invalid record type '{rt}'")
                self._validate_record_values(rt, vals)
                if len(vals) > 400:
                    raise RuntimeError("Max 400 values per record set")
                now = _now()
                rid = _gid("rrs-")
                existing = None
                if action == "UPSERT":
                    for r in records_at_name_type:
                        if si and r.set_identifier == si:
                            existing = r
                            break
                        elif not si:
                            existing = r
                            break
                    if existing:
                        rid = existing.record_set_id
                nr = RRS(
                    record_set_id=rid,
                    zone_id=zone_id,
                    record_name=nm,
                    record_type=rt,
                    ttl=rs.get("ttl", 300),
                    values=vals,
                    set_identifier=si,
                    routing_policy=rp,
                    weight=rs.get("weight"),
                    failover_mode=rs.get("failover_mode"),
                    geo_continent=rs.get("geo_continent"),
                    geo_country=rs.get("geo_country"),
                    geo_subdivision=rs.get("geo_subdivision"),
                    geo_region=rs.get("geo_region"),
                    geo_bias=rs.get("geo_bias"),
                    geo_coordinates=rs.get("geo_coordinates"),
                    cidr_collection_id=rs.get("cidr_collection_id"),
                    cidr_location_name=rs.get("cidr_location_name"),
                    is_alias=rs.get("is_alias", False),
                    alias_target_zone_id=rs.get("alias_target_hosted_zone_id"),
                    alias_target_dns_name=rs.get("alias_target_dns_name"),
                    evaluate_target_health=rs.get("evaluate_target_health", False),
                    multi_value_answer=rs.get("multi_value_answer", False),
                    hc_ref_id=rs.get("health_check_id"),
                    created_at=now,
                )
                self._validate_cname(nr, zone, records_at_name, valid, deleting)
                self._validate_routing_policy(nr, records_at_name_type, valid, deleting)
                self._validate_alias_apex(nr, zone)
                self._validate_hc_ref(nr.hc_ref_id, nr)
                # Failover PRIMARY requires SECONDARY
                if rp == "failover" and nr.failover_mode == "PRIMARY":
                    has_sec = False
                    for r in self._records_by_name_type(zone_id, nm, rt):
                        if r.record_set_id == rid or r.record_set_id in deleting:
                            continue
                        if r.routing_policy == "failover" and r.failover_mode == "SECONDARY":
                            has_sec = True
                            break
                    if not has_sec and valid:
                        for pa, ps, pr in valid:
                            if pr.record_set_id == rid:
                                continue
                            if pr.record_name.lower() == nm.lower() and pr.record_type == rt and pr.routing_policy == "failover" and pr.failover_mode == "SECONDARY":
                                has_sec = True
                                break
                    if not has_sec and action == "CREATE" and not existing:
                        raise RuntimeError("Failover PRIMARY requires a SECONDARY")
                # All-zero weighted group detection
                if rp == "weighted" and nr.weight is not None and nr.weight == 0:
                    wr = [
                        r for r in self._records_by_name_type(zone_id, nm, rt)
                        if r.record_set_id not in deleting and r.routing_policy == "weighted"
                    ]
                    pw = []
                    if valid:
                        for pa, ps, pr in valid:
                            if pr.record_set_id == rid:
                                continue
                            if pr.record_name.lower() == nm.lower() and pr.record_type == rt and pr.routing_policy == "weighted":
                                pw.append(pr)
                    if len(wr) + len(pw) > 0:
                        all_zero = (
                            all(r.weight is not None and r.weight == 0 for r in wr)
                            and all(pr.weight is not None and pr.weight == 0 for pr in pw)
                        )
                        if all_zero:
                            raise RuntimeError(
                                f"All weighted records for '{nm}' type '{rt}' have weight zero"
                            )
                valid.append((action, rs, nr))
            elif action == "DELETE":
                tg = records_at_name_type
                if si:
                    tg = [t for t in tg if t.set_identifier == si]
                if not tg:
                    raise RuntimeError(f"No matching record at '{nm}' type '{rt}' for deletion")
                t = tg[0]
                if t.record_type == "SOA":
                    raise RuntimeError("Cannot delete auto-created SOA")
                if t.record_type == "NS":
                    raise RuntimeError("Cannot delete auto-created NS")
                valid.append((action, rs, t))
        for a, rs, ro in valid:
            if a in ("CREATE", "UPSERT"):
                self.config.record_sets[ro.record_set_id] = ro
            elif a == "DELETE":
                self.config.record_sets.pop(ro.record_set_id, None)
        zone.rrs_count = len(self._records_in_zone(zone_id))
        ch = self._create_change(description)
        self._set_zone_pending(zone_id, ch.change_id)
        return {"change_info": ch.model_dump()}

    @tool
    def list_resource_record_sets(
        self,
        zone_id: str,
        max_items: int = 100,
        start_record_name: Optional[str] = None,
        start_record_type: Optional[str] = None,
        start_record_identifier: Optional[str] = None,
    ) -> dict:
        """Lists resource record sets in a hosted zone.

        Args:
            zone_id: The ID of the hosted zone.
            max_items: Maximum records to return.
            start_record_name: Pagination by name.
            start_record_type: Pagination by type.
            start_record_identifier: Pagination by identifier.

        Returns:
            Dictionary with resource_record_sets and pagination info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        zone = self._get_zone(zone_id)
        recs = sorted(
            self._records_in_zone(zone_id),
            key=lambda r: (r.record_name.lower(), r.record_type, r.set_identifier or ""),
        )
        si = 0
        if start_record_name:
            for i, r in enumerate(recs):
                if r.record_name.lower() == start_record_name.lower():
                    if start_record_type and r.record_type != start_record_type:
                        continue
                    if start_record_identifier and r.set_identifier != start_record_identifier:
                        continue
                    si = i
                    break
        sel = recs[si: si + max_items]
        truncated = (si + max_items) < len(recs)
        return {
            "resource_record_sets": [r.model_dump() for r in sel],
            "is_truncated": truncated,
            "next_record_name": sel[-1].record_name if truncated else None,
            "next_record_type": sel[-1].record_type if truncated else None,
            "next_record_identifier": sel[-1].set_identifier if truncated else None,
            "max_items": max_items,
        }

    @tool
    def create_health_check(
        self,
        caller_reference: str,
        check_type: str,
        ip_address: Optional[str] = None,
        fully_qualified_domain_name: Optional[str] = None,
        port: Optional[int] = None,
        resource_path: str = "/",
        search_string: Optional[str] = None,
        request_interval: int = 30,
        failure_threshold: int = 3,
        measure_latency: bool = False,
        inverted: bool = False,
        disabled: bool = False,
        enable_sni: bool = True,
        regions: Optional[List[str]] = None,
        insufficient_data_health_status: str = "LastKnownStatus",
        health_threshold: Optional[int] = None,
        child_health_checks: Optional[List[str]] = None,
        cloudwatch_alarm_name: Optional[str] = None,
        cloudwatch_alarm_region: Optional[str] = None,
    ) -> dict:
        """Creates a health check.

        Args:
            caller_reference: Unique idempotency token.
            check_type: Health check type (HTTP, HTTPS, etc.).
            ip_address: Endpoint IPv4 address.
            fully_qualified_domain_name: Endpoint domain name.
            port: Endpoint port.
            resource_path: Path for HTTP/HTTPS checks.
            search_string: String to search in response body.
            request_interval: Seconds between checks, 10 or 30.
            failure_threshold: Consecutive failures to mark unhealthy.
            measure_latency: Whether to record latency data.
            inverted: Invert pass/fail status.
            disabled: Whether disabled.
            enable_sni: Enable SNI for HTTPS.
            regions: Health checker regions, max 8.
            insufficient_data_health_status: Fallback status.
            health_threshold: Threshold for CALCULATED.
            child_health_checks: Child HC IDs for CALCULATED.
            cloudwatch_alarm_name: CloudWatch alarm name.
            cloudwatch_alarm_region: CloudWatch alarm region.

        Returns:
            Dictionary with health_check.
        """
        _check_throttle(self.config)
        self._auto_complete()
        now_time = time.time()
        if now_time - self.config.last_hc_create_time < HC_CREATE_COOLDOWN_SEC:
            raise RuntimeError(
                f"Health check creation limited to 1 per {HC_CREATE_COOLDOWN_SEC}s"
            )
        if len(self.config.health_checks) >= MAX_HEALTH_CHECKS:
            raise RuntimeError(f"Account limit of {MAX_HEALTH_CHECKS} health checks")
        if caller_reference in self.config.hc_caller_refs:
            raise RuntimeError(f"Health check caller_reference '{caller_reference}' exists")
        rg = regions or []
        chc = child_health_checks or []
        if len(rg) > 8:
            raise RuntimeError("Max 8 regions")
        ct = check_type
        if ct in ("HTTP", "HTTPS", "HTTP_STR_MATCH", "HTTPS_STR_MATCH", "TCP") and not ip_address and not fully_qualified_domain_name:
            raise RuntimeError(f"ip_address or FQDN required for {ct}")
        if ct in ("HTTP_STR_MATCH", "HTTPS_STR_MATCH") and not search_string:
            raise RuntimeError(f"search_string required for {ct}")
        if ct == "CLOUDWATCH_METRIC" and (not cloudwatch_alarm_name or not cloudwatch_alarm_region):
            raise RuntimeError("cloudwatch_alarm_name and region required for CLOUDWATCH_METRIC")
        if ct == "CALCULATED":
            if not chc:
                raise RuntimeError("child_health_checks required for CALCULATED")
            if health_threshold is None:
                health_threshold = len(chc)
            for c in chc:
                if c not in self.config.health_checks:
                    raise RuntimeError(f"Child health check '{c}' not found")
            self._detect_circular_dep("_new_hc", chc)
        if port is None:
            port = 80 if ct in ("HTTP", "HTTP_STR_MATCH") else 443 if ct in ("HTTPS", "HTTPS_STR_MATCH") else 80
        hc_id = _generate_hc_id()
        now = _now()
        hc = HealthCheck(
            check_id=hc_id,
            caller_reference=caller_reference,
            check_type=ct,
            ip_address=ip_address,
            fqdn=fully_qualified_domain_name,
            port=port,
            resource_path=resource_path,
            search_string=search_string,
            request_interval=request_interval,
            failure_threshold=failure_threshold,
            measure_latency=measure_latency,
            inverted=inverted,
            disabled=disabled,
            enable_sni=enable_sni,
            regions=rg,
            insufficient_data_health_status=insufficient_data_health_status,
            health_threshold=health_threshold,
            child_checks=chc,
            cw_alarm_name=cloudwatch_alarm_name,
            cw_alarm_region=cloudwatch_alarm_region,
            version=1,
            created_at=now,
        )
        self.config.health_checks[hc_id] = hc
        self.config.hc_caller_refs[caller_reference] = hc_id
        self.config.last_hc_create_time = now_time
        return {"health_check": hc.model_dump()}

    @tool
    def update_health_check(
        self,
        check_id: str,
        ip_address: Optional[str] = None,
        fully_qualified_domain_name: Optional[str] = None,
        port: Optional[int] = None,
        resource_path: Optional[str] = None,
        search_string: Optional[str] = None,
        request_interval: Optional[int] = None,
        failure_threshold: Optional[int] = None,
        measure_latency: Optional[bool] = None,
        inverted: Optional[bool] = None,
        disabled: Optional[bool] = None,
        enable_sni: Optional[bool] = None,
        regions: Optional[List[str]] = None,
        insufficient_data_health_status: Optional[str] = None,
        health_threshold: Optional[int] = None,
        child_health_checks: Optional[List[str]] = None,
    ) -> dict:
        """Updates mutable settings of a health check.

        Args:
            check_id: The ID of the health check to update.
            ip_address: Endpoint IPv4 address.
            fully_qualified_domain_name: Endpoint domain name.
            port: Endpoint port.
            resource_path: Path for HTTP/HTTPS checks.
            search_string: String to search in response body.
            request_interval: Seconds between checks, 10 or 30.
            failure_threshold: Consecutive failures to mark unhealthy.
            measure_latency: Whether to record latency data.
            inverted: Invert pass/fail status.
            disabled: Whether disabled.
            enable_sni: Enable SNI for HTTPS.
            regions: Health checker regions, max 8.
            insufficient_data_health_status: Fallback status.
            health_threshold: Threshold for CALCULATED.
            child_health_checks: Child HC IDs for CALCULATED.

        Returns:
            Dictionary with updated health_check.
        """
        _check_throttle(self.config)
        self._auto_complete()
        hc = self._get_hc(check_id)
        if regions is not None and len(regions) > 8:
            raise RuntimeError("Max 8 regions")
        um = {
            "ip_address": ip_address,
            "fqdn": fully_qualified_domain_name,
            "port": port,
            "resource_path": resource_path,
            "search_string": search_string,
            "request_interval": request_interval,
            "failure_threshold": failure_threshold,
            "measure_latency": measure_latency,
            "inverted": inverted,
            "disabled": disabled,
            "enable_sni": enable_sni,
            "regions": regions,
            "insufficient_data_health_status": insufficient_data_health_status,
            "health_threshold": health_threshold,
            "child_checks": child_health_checks,
        }
        nhc = child_health_checks if child_health_checks is not None else hc.child_checks
        if (hc.check_type == "CALCULATED") != bool(nhc):
            raise RuntimeError("Cannot switch between CALCULATED and non-CALCULATED")
        if child_health_checks is not None and len(child_health_checks) > 0:
            for c in child_health_checks:
                if c not in self.config.health_checks:
                    raise RuntimeError(f"Child health check '{c}' not found")
        for field, value in um.items():
            if value is not None:
                setattr(hc, field, value)
        hc.version += 1
        return {"health_check": hc.model_dump()}

    @tool
    def delete_health_check(self, check_id: str) -> dict:
        """Deletes a health check.

        Args:
            check_id: The ID of the health check to delete.

        Returns:
            Dictionary with success confirmation.
        """
        _check_throttle(self.config)
        self._auto_complete()
        hc = self._get_hc(check_id)
        for r in self.config.record_sets.values():
            if r.hc_ref_id == check_id:
                raise RuntimeError(f"Health check referenced by record '{r.record_set_id}'")
        for oh in self.config.health_checks.values():
            if oh.check_id != check_id and check_id in oh.child_checks:
                raise RuntimeError(f"Health check referenced as child")
        self.config.health_checks.pop(check_id, None)
        self.config.hc_caller_refs.pop(hc.caller_reference, None)
        return {"status": "SUCCESS", "health_check_id": check_id}

    @tool
    def get_health_check_status(self, check_id: str) -> dict:
        """Gets health check status.

        Args:
            check_id: The ID of the health check.

        Returns:
            Dictionary with observations.
        """
        _check_throttle(self.config)
        self._auto_complete()
        hc = self._get_hc(check_id)
        if hc.check_type == "CALCULATED":
            raise RuntimeError("get_health_check_status not supported for CALCULATED")
        obs = []
        for r in (hc.regions if hc.regions else ["us-east-1"]):
            obs.append({
                "ip_address": hc.ip_address or "0.0.0.0",
                "region": r,
                "status": "Healthy" if not hc.disabled else "Unhealthy",
                "check_time": _now(),
            })
        return {"observations": obs}

    @tool
    def list_health_checks(self, max_items: int = 100, marker: Optional[str] = None) -> dict:
        """Lists health checks.

        Args:
            max_items: Maximum health checks to return.
            marker: Pagination marker.

        Returns:
            Dictionary with health_checks and pagination info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        all_hcs = sorted(self.config.health_checks.values(), key=lambda h: h.check_id)
        si = 0
        if marker:
            for i, h in enumerate(all_hcs):
                if h.check_id == marker:
                    si = i + 1
                    break
        sel = all_hcs[si: si + max_items]
        truncated = (si + max_items) < len(all_hcs)
        return {
            "health_checks": [h.model_dump() for h in sel],
            "is_truncated": truncated,
            "marker": marker,
            "next_marker": sel[-1].check_id if truncated else None,
            "max_items": max_items,
        }

    @tool
    def enable_hosted_zone_dnssec(self, zone_id: str) -> dict:
        """Enables DNSSEC.

        Args:
            zone_id: The ID of the hosted zone.

        Returns:
            Dictionary with change_info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        z = self._get_zone(zone_id)
        aks = [k for k in self.config.key_signing_keys.values() if k.zone_id == zone_id and k.ksk_status == "active"]
        if not aks:
            any_ksks = [k for k in self.config.key_signing_keys.values() if k.zone_id == zone_id]
            if not any_ksks:
                raise RuntimeError(f"No KSKs for zone '{zone_id}'")
            raise RuntimeError(f"No active KSK for zone '{zone_id}'")
        z.dnssec_enabled = True
        ch = self._create_change(f"Enabled DNSSEC")
        self._set_zone_pending(zone_id, ch.change_id)
        return {"change_info": ch.model_dump()}

    @tool
    def disable_hosted_zone_dnssec(self, zone_id: str) -> dict:
        """Disables DNSSEC.

        Args:
            zone_id: The ID of the hosted zone.

        Returns:
            Dictionary with change_info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        z = self._get_zone(zone_id)
        z.dnssec_enabled = False
        ch = self._create_change(f"Disabled DNSSEC")
        self._set_zone_pending(zone_id, ch.change_id)
        return {"change_info": ch.model_dump()}

    @tool
    def create_key_signing_key(self, zone_id: str, ksk_name: str, key_algorithm: int = 13) -> dict:
        """Creates a KeySigningKey.

        Args:
            zone_id: The ID of the hosted zone.
            ksk_name: KSK name, 3-128 chars.
            key_algorithm: 13 for ECC, 8 for RSA.

        Returns:
            Dictionary with key_signing_key and change_info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        self._get_zone(zone_id)
        existing = [k for k in self.config.key_signing_keys.values() if k.zone_id == zone_id]
        if len(existing) >= MAX_KSKS_PER_ZONE:
            raise RuntimeError(f"Max {MAX_KSKS_PER_ZONE} KSKs per zone")
        ksk_id = _gid("ksk-")
        now = _now()
        ksk_obj = KSK(
            ksk_id=ksk_id,
            zone_id=zone_id,
            ksk_name=ksk_name,
            ksk_status="active",
            key_algorithm=key_algorithm,
            created_at=now,
        )
        self.config.key_signing_keys[ksk_id] = ksk_obj
        ch = self._create_change(f"Created KSK {ksk_name}")
        return {"key_signing_key": ksk_obj.model_dump(), "change_info": ch.model_dump()}

    @tool
    def deactivate_key_signing_key(self, zone_id: str, ksk_id: str) -> dict:
        """Deactivates a KeySigningKey.

        Args:
            zone_id: The ID of the hosted zone.
            ksk_id: The ID of the KSK to deactivate.

        Returns:
            Dictionary with change_info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        self._get_zone(zone_id)
        k = self.config.key_signing_keys.get(ksk_id)
        if k is None:
            raise RuntimeError(f"KSK '{ksk_id}' not found")
        if k.zone_id != zone_id:
            raise RuntimeError("KSK does not belong to zone")
        if k.ksk_status != "active":
            raise RuntimeError(f"KSK is '{k.ksk_status}', only ACTIVE can be deactivated")
        k.ksk_status = "inactive"
        return {"change_info": self._create_change(f"Deactivated KSK").model_dump()}

    @tool
    def delete_key_signing_key(self, zone_id: str, ksk_id: str) -> dict:
        """Deletes a KeySigningKey.

        Args:
            zone_id: The ID of the hosted zone.
            ksk_id: The ID of the KSK to delete.

        Returns:
            Dictionary with change_info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        self._get_zone(zone_id)
        k = self.config.key_signing_keys.get(ksk_id)
        if k is None:
            raise RuntimeError(f"KSK '{ksk_id}' not found")
        if k.zone_id != zone_id:
            raise RuntimeError("KSK does not belong to zone")
        if k.ksk_status != "inactive":
            raise RuntimeError(f"KSK is '{k.ksk_status}', must be deactivated first")
        self.config.key_signing_keys.pop(ksk_id, None)
        return {"change_info": self._create_change(f"Deleted KSK").model_dump()}

    @tool
    def create_cidr_collection(self, collection_name: str) -> dict:
        """Creates a CIDR collection.

        Args:
            collection_name: Collection name, 1-64 chars.

        Returns:
            Dictionary with cidr_collection.
        """
        _check_throttle(self.config)
        self._auto_complete()
        if len(self.config.cidr_collections) >= MAX_CIDR_COLLECTIONS:
            raise RuntimeError(f"Max {MAX_CIDR_COLLECTIONS} collections")
        cid = _gid("coll-")
        c = CidrCollection(coll_id=cid, coll_name=collection_name, created_at=_now())
        self.config.cidr_collections[cid] = c
        return {"cidr_collection": c.model_dump()}

    @tool
    def change_cidr_collection(self, cidr_coll_id: str, changes: List[dict]) -> dict:
        """Adds or removes CIDR blocks.

        Args:
            cidr_coll_id: The ID of the collection.
            changes: List of changes with action, location_name, cidr_list.

        Returns:
            Dictionary with updated collection state.
        """
        _check_throttle(self.config)
        self._auto_complete()
        c = self._get_coll(cidr_coll_id)
        for cs in changes:
            action = cs.get("action", "PUT").upper()
            if action not in ("PUT", "DELETE_IF_EXISTS"):
                raise RuntimeError(f"Invalid action '{action}'")
            ln = cs.get("location_name", "")
            cl = cs.get("cidr_list", [])
            if action == "PUT":
                for cidr in cl:
                    try:
                        ipaddress.IPv4Network(cidr, strict=False)
                    except ValueError as e:
                        raise RuntimeError(f"Invalid CIDR '{cidr}': {e}")
                    num_blocks = len(
                        [b for b in self.config.cidr_blocks.values() if b.coll_id == cidr_coll_id]
                    )
                    if num_blocks >= MAX_CIDR_BLOCKS_PER_COLLECTION:
                        raise RuntimeError(
                            f"Max {MAX_CIDR_BLOCKS_PER_COLLECTION} blocks per collection"
                        )
                    bid = _gid("cblk-")
                    self.config.cidr_blocks[bid] = CidrBlock(
                        block_id=bid,
                        coll_id=cidr_coll_id,
                        location_name=ln,
                        cidr=cidr,
                    )
            elif action == "DELETE_IF_EXISTS":
                for cidr in cl:
                    to_remove = [
                        b for b in self.config.cidr_blocks.values()
                        if b.coll_id == cidr_coll_id and b.location_name == ln and b.cidr == cidr
                    ]
                    for br in to_remove:
                        self.config.cidr_blocks.pop(br.block_id, None)
        ub = [b for b in self.config.cidr_blocks.values() if b.coll_id == cidr_coll_id]
        return {"collection": c.model_dump(), "blocks": [b.model_dump() for b in ub]}

    @tool
    def list_cidr_collections(self, max_items: int = 100) -> dict:
        """Lists CIDR collections.

        Args:
            max_items: Maximum collections to return.

        Returns:
            Dictionary with cidr_collections and pagination info.
        """
        _check_throttle(self.config)
        self._auto_complete()
        all_colls = sorted(self.config.cidr_collections.values(), key=lambda c: c.coll_id)
        sel = all_colls[:max_items]
        return {
            "cidr_collections": [c.model_dump() for c in sel],
            "is_truncated": len(all_colls) > max_items,
            "max_items": max_items,
        }


TOOL_CLASS = DnsManager
