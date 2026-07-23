"""
DnsManager - A DNS management environment modeled after Amazon Route53.
Domain: ip
"""

import ipaddress
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ============================================================
# Pydantic Models — Database Schema
# ============================================================


class ChangeInfo(BaseModel):
    """Tracks propagation status of a change operation."""
    change_id: str = Field(..., description="Change ID, format /change/C...")
    status: str = Field(default="pending", pattern=r"^(pending|insync)$", description="Propagation status")
    comment: str = Field(default="", max_length=256, description="Optional comment")
    submitted_at: str = Field(..., description="ISO 8601 timestamp")


class CidrBlock(BaseModel):
    """A CIDR block within a collection location."""
    block_id: str = Field(..., description="Auto-generated unique identifier")
    collection_id: str = Field(..., description="Parent CidrCollection ID")
    location_name: str = Field(..., max_length=64, description="Location name within collection")
    cidr: str = Field(..., description="CIDR notation, e.g. 203.0.113.0/24")


class CidrCollection(BaseModel):
    """Groups CIDR blocks for IP-based routing."""
    collection_id: str = Field(..., description="Auto-generated unique identifier")
    name: str = Field(..., max_length=64, description="Collection name")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class KeySigningKey(BaseModel):
    """Used for DNSSEC signing of a hosted zone."""
    key_signing_key_id: str = Field(..., description="Auto-generated unique identifier")
    hosted_zone_id: str = Field(..., description="Parent HostedZone ID")
    name: str = Field(..., description="KSK name, 3-128 chars, alphanumeric + hyphens")
    status: str = Field(default="active", pattern=r"^(active|inactive|action_needed|internal_failure)$", description="KSK status")
    key_algorithm: int = Field(default=13, description="DNSSEC algorithm: 13 (ECC) or 8 (RSA)")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class HealthCheck(BaseModel):
    """Monitors endpoint health for use with routing policies."""
    health_check_id: str = Field(..., description="Unique identifier")
    caller_reference: str = Field(..., max_length=64, description="Idempotency token")
    type: str = Field(..., pattern=r"^(HTTP|HTTPS|HTTP_STR_MATCH|HTTPS_STR_MATCH|TCP|CLOUDWATCH_METRIC|CALCULATED)$", description="Health check type")
    ip_address: Optional[str] = Field(default=None, description="Endpoint IPv4 address")
    fully_qualified_domain_name: Optional[str] = Field(default=None, max_length=255, description="Endpoint domain name")
    port: Optional[int] = Field(default=None, ge=1, le=65535, description="Endpoint port")
    resource_path: str = Field(default="/", max_length=255, description="Path for HTTP/HTTPS checks")
    search_string: Optional[str] = Field(default=None, max_length=255, description="String to search in response body")
    request_interval: int = Field(default=30, description="Seconds between checks: 10 or 30")
    failure_threshold: int = Field(default=3, ge=1, le=10, description="Consecutive failures to mark unhealthy")
    measure_latency: bool = Field(default=False, description="Record latency data")
    inverted: bool = Field(default=False, description="Invert pass/fail")
    disabled: bool = Field(default=False, description="Disable the health check")
    enable_sni: bool = Field(default=True, description="Enable SNI for HTTPS")
    regions: List[str] = Field(default=[], description="Health checker regions (max 8)")
    insufficient_data_health_status: str = Field(default="LastKnownStatus", pattern=r"^(Healthy|Unhealthy|LastKnownStatus)$", description="Status when insufficient data")
    health_threshold: Optional[int] = Field(default=None, ge=1, le=255, description="For CALCULATED: children that must be healthy")
    child_health_checks: List[str] = Field(default=[], description="For CALCULATED: child health check IDs")
    cloudwatch_alarm_name: Optional[str] = Field(default=None, description="For CLOUDWATCH_METRIC: alarm name")
    cloudwatch_alarm_region: Optional[str] = Field(default=None, description="For CLOUDWATCH_METRIC: alarm region")
    version: int = Field(default=1, ge=1, description="Health check version, incremented on update")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class ResourceRecordSet(BaseModel):
    """A DNS record that defines how traffic is routed for a domain/subdomain."""
    record_set_id: str = Field(..., description="Auto-generated unique identifier")
    hosted_zone_id: str = Field(..., description="Parent HostedZone ID")
    name: str = Field(..., max_length=1024, description="Domain/subdomain name")
    type: str = Field(..., pattern=r"^(A|AAAA|CAA|CNAME|DS|HTTPS|MX|NAPTR|NS|PTR|SOA|SPF|SRV|SSHFP|SVCB|TLSA|TXT)$", description="DNS record type")
    ttl: int = Field(default=300, ge=0, le=2147483647, description="Time-to-live in seconds")
    values: List[str] = Field(default=[], description="Record values (max 400)")
    set_identifier: Optional[str] = Field(default=None, max_length=128, description="Unique identifier within name+type group for non-simple routing")
    routing_policy: str = Field(default="simple", pattern=r"^(simple|weighted|failover|geolocation|latency|multivalue|ip_based|geoproximity)$", description="Routing policy")
    weight: Optional[int] = Field(default=None, ge=0, le=255, description="Weight for weighted routing")
    failover_mode: Optional[str] = Field(default=None, pattern=r"^(PRIMARY|SECONDARY)$", description="Failover mode")
    geo_continent: Optional[str] = Field(default=None, description="Continent code for geolocation")
    geo_country: Optional[str] = Field(default=None, description="Country code for geolocation")
    geo_subdivision: Optional[str] = Field(default=None, description="Subdivision code for geolocation")
    geo_region: Optional[str] = Field(default=None, description="AWS region for latency routing")
    geo_bias: int = Field(default=0, ge=-99, le=99, description="Bias for geoproximity")
    geo_coordinates: Optional[str] = Field(default=None, description="Lat,lon for geoproximity")
    cidr_collection_id: Optional[str] = Field(default=None, description="CIDR collection for IP-based routing")
    cidr_location_name: Optional[str] = Field(default=None, description="Location in CIDR collection")
    is_alias: bool = Field(default=False, description="Whether this is an alias record")
    alias_target_hosted_zone_id: Optional[str] = Field(default=None, description="Target hosted zone ID for alias")
    alias_target_dns_name: Optional[str] = Field(default=None, description="Target DNS name for alias")
    evaluate_target_health: bool = Field(default=False, description="Evaluate target health for alias")
    multi_value_answer: bool = Field(default=False, description="Enable multivalue answer")
    health_check_id: Optional[str] = Field(default=None, description="Associated health check ID")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class HostedZone(BaseModel):
    """Container for DNS records for a domain."""
    hosted_zone_id: str = Field(..., description="Unique identifier, format Z[0-9A-Z]{13}")
    name: str = Field(..., max_length=1024, description="Fully qualified domain name")
    caller_reference: str = Field(..., max_length=128, description="Idempotency token")
    comment: str = Field(default="", max_length=256, description="Optional description")
    is_private: bool = Field(default=False, description="Whether this is a private hosted zone")
    vpc_id: Optional[str] = Field(default=None, description="Associated VPC for private zones")
    resource_record_set_count: int = Field(default=2, ge=2, description="Number of record sets in zone")
    state: str = Field(default="pending", pattern=r"^(pending|insync)$", description="Propagation status")
    dnssec_enabled: bool = Field(default=False, description="Whether DNSSEC signing is active")
    name_servers: List[str] = Field(default=[], description="Authoritative name servers")
    created_at: str = Field(..., description="ISO 8601 timestamp")


class DnsManagerState(BaseModel):
    """Top-level scenario model holding the full DNS manager state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time")
    hosted_zones: Dict[str, HostedZone] = Field(default={}, description="Hosted zones keyed by zone ID")
    record_sets: Dict[str, ResourceRecordSet] = Field(default={}, description="Record sets keyed by record set ID")
    health_checks: Dict[str, HealthCheck] = Field(default={}, description="Health checks keyed by health check ID")
    key_signing_keys: Dict[str, KeySigningKey] = Field(default={}, description="KSKs keyed by KSK ID")
    cidr_collections: Dict[str, CidrCollection] = Field(default={}, description="CIDR collections keyed by collection ID")
    cidr_blocks: Dict[str, CidrBlock] = Field(default={}, description="CIDR blocks keyed by block ID")
    changes: Dict[str, ChangeInfo] = Field(default={}, description="Change info keyed by change ID")
    next_zone_counter: int = Field(default=1, ge=1, description="Counter for deterministic zone ID generation")
    next_record_counter: int = Field(default=1, ge=1, description="Counter for deterministic record set ID generation")
    next_health_check_counter: int = Field(default=1, ge=1, description="Counter for health check ID generation")
    next_change_counter: int = Field(default=1, ge=1, description="Counter for change ID generation")
    next_ksk_counter: int = Field(default=1, ge=1, description="Counter for KSK ID generation")
    next_cidr_collection_counter: int = Field(default=1, ge=1, description="Counter for CIDR collection ID generation")
    next_cidr_block_counter: int = Field(default=1, ge=1, description="Counter for CIDR block ID generation")
    request_counts: Dict[str, int] = Field(default={}, description="Request count per timestamp for rate limiting")
    health_check_creation_times: List[str] = Field(default=[], description="Timestamps of health check creations")
    pending_zone_changes: Dict[str, str] = Field(default={}, description="Map zone_id -> change_id for pending changes")
    caller_references: Dict[str, str] = Field(default={}, description="Map caller_reference -> resource type for idempotency")


DATABASE_SCHEMA = [
    ChangeInfo, CidrBlock, CidrCollection, KeySigningKey,
    HealthCheck, ResourceRecordSet, HostedZone, DnsManagerState
]

# ============================================================
# Helper functions
# ============================================================

_NAME_SERVERS = [
    "ns-2048.awsdns-64.com",
    "ns-2049.awsdns-65.net",
    "ns-2050.awsdns-66.org",
    "ns-2051.awsdns-67.co.uk",
    "ns-100.awsdns-12.com",
    "ns-101.awsdns-13.net",
    "ns-102.awsdns-14.org",
    "ns-103.awsdns-15.co.uk",
]

_VALID_HEALTH_CHECK_REGIONS = [
    "us-west-1", "us-west-2", "us-east-1", "eu-west-1",
    "eu-central-1", "ap-southeast-1", "ap-southeast-2",
    "ap-northeast-1", "ap-south-1", "sa-east-1",
    "ap-northeast-2", "ap-northeast-3", "eu-west-2",
    "eu-west-3", "eu-north-1", "ca-central-1",
]

_CONTINENT_CODES = {"AF", "AN", "AS", "EU", "NA", "OC", "SA"}

_GEO_COUNTRY_TO_CONTINENT = {
    "US": "NA", "CA": "NA", "DE": "EU", "FR": "EU", "GB": "EU",
    "JP": "AS", "AU": "OC", "BR": "SA", "IN": "AS", "ZA": "AF",
}


def _base36(num: int, length: int) -> str:
    """Encode an integer as a base-36 string of exactly `length` chars, left-padded with zeros."""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    result = []
    for _ in range(length):
        result.append(chars[num % 36])
        num //= 36
    return "".join(reversed(result))


def _normalize_name(name: str) -> str:
    """Ensure a domain name ends with a trailing dot."""
    name = name.strip()
    if not name.endswith("."):
        name += "."
    return name


def _parse_iso(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string (with optional Z suffix)."""
    s = ts.replace("Z", "+00:00")
    return datetime.fromisoformat(s)


def _format_iso(dt: datetime) -> str:
    """Format a datetime as ISO-8601 with Z suffix, including millisecond precision."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _advance_time(current: str, seconds: float = 1.0) -> str:
    """Advance a timestamp by a given number of seconds."""
    dt = _parse_iso(current)
    dt += timedelta(seconds=seconds)
    return _format_iso(dt)


def _time_diff_seconds(later: str, earlier: str) -> float:
    """Return the difference in seconds between two timestamps (later - earlier)."""
    return (_parse_iso(later) - _parse_iso(earlier)).total_seconds()


def _is_valid_ipv4(value: str) -> bool:
    """Check if a string is a valid IPv4 address."""
    try:
        ipaddress.IPv4Address(value)
        return True
    except (ipaddress.AddressValueError, ValueError):
        return False


def _is_valid_ipv6(value: str) -> bool:
    """Check if a string is a valid IPv6 address."""
    try:
        ipaddress.IPv6Address(value)
        return True
    except (ipaddress.AddressValueError, ValueError):
        return False


def _is_valid_cidr(value: str) -> bool:
    """Check if a string is a valid CIDR notation."""
    try:
        ipaddress.IPv4Network(value, strict=False)
        return True
    except (ipaddress.NetmaskValueError, ipaddress.AddressValueError, ValueError):
        return False


def _validate_record_value(record_type: str, value: str) -> Optional[str]:
    """Validate a single record value against the expected format for the type.
    Returns an error message string, or None if valid."""
    if record_type == "A":
        if not _is_valid_ipv4(value):
            return f"Invalid IPv4 address: {value}"
    elif record_type == "AAAA":
        if not _is_valid_ipv6(value):
            return f"Invalid IPv6 address: {value}"
    elif record_type == "MX":
        parts = value.split()
        if len(parts) != 2:
            return f"MX value must be '<priority> <hostname>', got: {value}"
        try:
            prio = int(parts[0])
            if not 0 <= prio <= 65535:
                return f"MX priority must be 0-65535, got: {prio}"
        except ValueError:
            return f"MX priority must be an integer, got: {parts[0]}"
    elif record_type == "TXT":
        if not (value.startswith('"') and value.endswith('"')):
            return f"TXT value must be a quoted string, got: {value}"
        inner = value[1:-1]
        if len(inner) > 255:
            return f"TXT string exceeds 255 characters: {len(inner)}"
    elif record_type == "SRV":
        parts = value.split()
        if len(parts) != 4:
            return f"SRV value must be '<priority> <weight> <port> <target>', got: {value}"
        try:
            int(parts[0])
            int(parts[1])
            port = int(parts[2])
            if not 0 <= port <= 65535:
                return f"SRV port must be 0-65535, got: {port}"
        except ValueError:
            return f"SRV numeric fields must be integers, got: {value}"
    elif record_type == "CAA":
        parts = value.split(None, 2)
        if len(parts) != 3:
            return f"CAA value must be '<flags> <tag> <value>', got: {value}"
        try:
            flags = int(parts[0])
            if flags not in (0, 128):
                return f"CAA flags must be 0 or 128, got: {flags}"
        except ValueError:
            return f"CAA flags must be an integer, got: {parts[0]}"
        if parts[1] not in ("issue", "issuewild", "iodef"):
            return f"CAA tag must be issue, issuewild, or iodef, got: {parts[1]}"
    elif record_type == "SOA":
        parts = value.split()
        if len(parts) != 7:
            return f"SOA value must have 7 parts, got {len(parts)}"
    return None


# ============================================================
# Environment Class — DnsManager
# ============================================================


class DnsManager:
    """A DNS management environment modeled after Amazon Route53.

    Manages hosted zones, resource record sets, health checks,
    DNSSEC signing, CIDR collections for IP-based routing,
    and change batches with transactional semantics.
    """

    def __init__(self, config: dict):
        """Initialize the DNS manager; ALL state lives in self.config."""
        self.config = DnsManagerState(**config)
        # If the state is fresh (no hosted zones), populate seed data
        if not self.config.hosted_zones:
            self._init_seed_data()

    # ----------------------------------------------------------
    # Change propagation
    # ----------------------------------------------------------

    def _propagate_changes(self) -> None:
        """Advance pending changes that have had enough time to propagate.
        A change becomes 'insync' after 1 second of simulation time.
        """
        now = self.config.current_time
        completed = []
        for zone_id, change_id in list(self.config.pending_zone_changes.items()):
            change = self.config.changes.get(change_id)
            if change and change.status == "pending":
                if _time_diff_seconds(now, change.submitted_at) >= 1.0:
                    change.status = "insync"
                    if zone_id in self.config.hosted_zones:
                        self.config.hosted_zones[zone_id].state = "insync"
                    completed.append(zone_id)
            else:
                # Clean up stale entries
                completed.append(zone_id)
        for zone_id in completed:
            self.config.pending_zone_changes.pop(zone_id, None)

    # ----------------------------------------------------------
    # ID Generation
    # ----------------------------------------------------------

    def _gen_zone_id(self) -> str:
        c = self.config.next_zone_counter
        self.config.next_zone_counter = c + 1
        return "Z" + _base36(c, 13)

    def _gen_record_id(self) -> str:
        c = self.config.next_record_counter
        self.config.next_record_counter = c + 1
        return "RS" + _base36(c, 10)

    def _gen_health_check_id(self) -> str:
        c = self.config.next_health_check_counter
        self.config.next_health_check_counter = c + 1
        return f"{c:012x}"

    def _gen_change_id(self) -> str:
        c = self.config.next_change_counter
        self.config.next_change_counter = c + 1
        return "/change/C" + _base36(c, 13)

    def _gen_ksk_id(self) -> str:
        c = self.config.next_ksk_counter
        self.config.next_ksk_counter = c + 1
        return "KSK" + _base36(c, 10)

    def _gen_collection_id(self) -> str:
        c = self.config.next_cidr_collection_counter
        self.config.next_cidr_collection_counter = c + 1
        return "CIDRCOL" + _base36(c, 8)

    def _gen_block_id(self) -> str:
        c = self.config.next_cidr_block_counter
        self.config.next_cidr_block_counter = c + 1
        return "CIDRBLK" + _base36(c, 8)

    # ----------------------------------------------------------
    # Time helpers
    # ----------------------------------------------------------

    def _current_iso(self) -> str:
        return self.config.current_time

    def _tick(self, seconds: float = 0.1) -> str:
        """Advance simulation time and return the new timestamp."""
        self.config.current_time = _advance_time(self.config.current_time, seconds)
        return self.config.current_time

    # ----------------------------------------------------------
    # Name helpers
    # ----------------------------------------------------------

    def _zone_name(self, zone_id: str) -> str:
        """Get the normalized domain name for a hosted zone."""
        return self.config.hosted_zones[zone_id].name

    def _resolve_name(self, name: str, zone_name: str) -> str:
        """Resolve a possibly-relative name to a fully qualified name within the zone."""
        name = name.strip()
        if name.endswith("."):
            return name
        # If name is the zone apex without trailing dot, add it
        if name == zone_name.rstrip("."):
            return zone_name
        return name + "." + zone_name

    def _is_apex(self, name: str, zone_name: str) -> bool:
        """Check if a name is the zone apex."""
        name = _normalize_name(name)
        return name == zone_name

    def _get_zone(self, zone_id: str) -> HostedZone:
        """Get a hosted zone or raise an error."""
        zone = self.config.hosted_zones.get(zone_id)
        if zone is None:
            raise ValueError(f"NoSuchHostedZone: hosted zone '{zone_id}' not found")
        return zone

    # ----------------------------------------------------------
    # Rate limiting
    # ----------------------------------------------------------

    def _check_api_rate_limit(self) -> None:
        """Enforce 5 requests per second per account."""
        t = self.config.current_time
        counts = self.config.request_counts
        current_count = counts.get(t, 0)
        if current_count >= 5:
            raise ValueError("Throttling: Rate exceeded (5 req/s per account)")
        counts[t] = current_count + 1

    def _check_health_check_rate(self) -> None:
        """Enforce 1 create_health_check per 2 seconds."""
        now = self.config.current_time
        for t in self.config.health_check_creation_times:
            if _time_diff_seconds(now, t) < 2.0:
                raise ValueError("Throttling: CreateHealthCheck rate exceeded (1 per 2 seconds)")

    def _record_health_check_creation(self) -> None:
        """Record a health check creation timestamp."""
        self.config.health_check_creation_times.append(self.config.current_time)

    # ----------------------------------------------------------
    # Auto-creation helpers
    # ----------------------------------------------------------

    def _auto_create_ns_soa(self, zone: HostedZone) -> List[str]:
        """Auto-create NS and SOA record sets for a public zone.
        Returns the list of created record set IDs."""
        created = []
        zone_name = zone.name

        # Assign 4 name servers deterministically based on counter
        idx = (self.config.next_zone_counter - 1) % 8
        ns_list = _NAME_SERVERS[idx:idx + 4]
        if len(ns_list) < 4:
            ns_list += _NAME_SERVERS[:4 - len(ns_list)]
        zone.name_servers = list(ns_list)

        # Create NS record
        ns_id = self._gen_record_id()
        ns_record = ResourceRecordSet(
            record_set_id=ns_id,
            hosted_zone_id=zone.hosted_zone_id,
            name=zone_name,
            type="NS",
            ttl=172800,
            values=ns_list,
            created_at=self._current_iso(),
        )
        self.config.record_sets[ns_id] = ns_record
        created.append(ns_id)

        # Create SOA record
        soa_id = self._gen_record_id()
        soa_value = f"{ns_list[0]} hostmaster.{zone_name} 1 7200 900 1209600 86400"
        soa_record = ResourceRecordSet(
            record_set_id=soa_id,
            hosted_zone_id=zone.hosted_zone_id,
            name=zone_name,
            type="SOA",
            ttl=900,
            values=[soa_value],
            created_at=self._current_iso(),
        )
        self.config.record_sets[soa_id] = soa_record
        created.append(soa_id)

        zone.resource_record_set_count = 2
        return created

    def _change_zone_state(self, zone_id: str, new_state: str) -> None:
        """Update a zone's state."""
        zone = self.config.hosted_zones[zone_id]
        zone.state = new_state

    # ----------------------------------------------------------
    # Validation helpers
    # ----------------------------------------------------------

    def _find_records_for_zone(self, zone_id: str) -> List[ResourceRecordSet]:
        """Get all record sets in a zone."""
        return [rs for rs in self.config.record_sets.values() if rs.hosted_zone_id == zone_id]

    def _find_records_by_name_type(self, zone_id: str, name: str, rec_type: str) -> List[ResourceRecordSet]:
        """Find record sets matching a given name and type in a zone."""
        return [
            rs for rs in self.config.record_sets.values()
            if rs.hosted_zone_id == zone_id and rs.name == name and rs.type == rec_type
        ]

    def _find_record_by_name_type_identifier(self, zone_id: str, name: str, rec_type: str, identifier: Optional[str]) -> Optional[ResourceRecordSet]:
        """Find a record set by its unique key (name + type + set_identifier)."""
        for rs in self.config.record_sets.values():
            if rs.hosted_zone_id == zone_id and rs.name == name and rs.type == rec_type and rs.set_identifier == identifier:
                return rs
        return None

    def _validate_record_set_spec(
        self,
        spec: dict,
        zone: HostedZone,
        existing_records: List[ResourceRecordSet],
        new_records: List[dict],
        batch_new_names: set,
    ) -> Optional[str]:
        """Validate a resource record set spec against all constraints.
        Returns an error message string, or None if valid.

        Args:
            spec: The record set dict to validate.
            zone: The parent hosted zone.
            existing_records: All existing records in the zone.
            new_records: All new record specs in the current batch (including this one).
            batch_new_names: Set of (name, type) tuples being created/upserted in the batch.
        """
        name = spec.get("name", "")
        rec_type = spec.get("type", "")
        values = spec.get("values", [])
        routing_policy = spec.get("routing_policy", "simple")
        set_identifier = spec.get("set_identifier")
        health_check_id = spec.get("health_check_id")
        is_alias = spec.get("is_alias", False)
        weight = spec.get("weight")
        ttl = spec.get("ttl", 300)
        cidr_collection_id = spec.get("cidr_collection_id")
        cidr_location_name = spec.get("cidr_location_name")

        zone_name = zone.name

        # Resolve name
        fq_name = _normalize_name(name)

        # --- Basic field validation ---

        # TTL range
        if not isinstance(ttl, int) or ttl < 0 or ttl > 2147483647:
            return "InvalidChangeBatch: TTL must be 0-2147483647"

        # Type must be valid
        valid_types = {"A", "AAAA", "CAA", "CNAME", "DS", "HTTPS", "MX", "NAPTR", "NS", "PTR", "SOA", "SPF", "SRV", "SSHFP", "SVCB", "TLSA", "TXT"}
        if rec_type not in valid_types:
            return f"InvalidChangeBatch: Unsupported record type: {rec_type}"

        # CNAME at apex (G6)
        if rec_type == "CNAME" and self._is_apex(fq_name, zone_name):
            return "InvalidChangeBatch: CNAME record at zone apex is not allowed"

        # CNAME exclusivity (G7, G8)
        cname_exists = any(
            rs.name == fq_name and rs.type == "CNAME"
            for rs in existing_records
        )
        cname_in_batch = (fq_name, "CNAME") in batch_new_names

        if rec_type == "CNAME":
            # Check if any other type exists at this name
            other_exists = any(
                rs.name == fq_name and rs.type != "CNAME"
                for rs in existing_records
            )
            other_in_batch = any(
                n == fq_name and t != "CNAME"
                for n, t in batch_new_names
            )
            if other_exists or other_in_batch:
                return f"InvalidChangeBatch: Cannot create CNAME at '{fq_name}' — other record types exist"
        else:
            # Check if CNAME exists at this name
            if cname_exists or cname_in_batch:
                return f"InvalidChangeBatch: Cannot create {rec_type} record at '{fq_name}' — CNAME already exists"

        # SetIdentifier requirement for non-simple (G9)
        non_simple_policies = {"weighted", "failover", "geolocation", "latency", "multivalue", "ip_based", "geoproximity"}
        if routing_policy in non_simple_policies and not set_identifier:
            return "InvalidChangeBatch: Non-simple routing policy requires set_identifier"

        # Health check association (G10, G11)
        if health_check_id:
            if routing_policy == "simple":
                return "InvalidChangeBatch: Health check cannot be associated with simple routing policy"
            hc = self.config.health_checks.get(health_check_id)
            if hc is None:
                raise ValueError(f"NoSuchHealthCheck: health check '{health_check_id}' not found")
            # Health check must have a set_identifier (implied by G10)

        # Weight range (G31)
        if routing_policy == "weighted" and weight is not None:
            if not isinstance(weight, int) or weight < 0 or weight > 255:
                return "InvalidChangeBatch: Weight must be 0-255"

        # Alias record validation (G39)
        if is_alias:
            alias_zone_id = spec.get("alias_target_hosted_zone_id")
            alias_dns = spec.get("alias_target_dns_name")
            if not alias_zone_id or not alias_dns:
                return "InvalidChangeBatch: Alias records require both alias_target_hosted_zone_id and alias_target_dns_name"

        # IP-based routing requires CIDR collection (G30)
        if routing_policy == "ip_based":
            if not cidr_collection_id or not cidr_location_name:
                return "InvalidChangeBatch: IP-based routing requires cidr_collection_id and cidr_location_name"
            collection = self.config.cidr_collections.get(cidr_collection_id)
            if collection is None:
                return f"InvalidChangeBatch: CIDR collection '{cidr_collection_id}' not found"
            # Check that at least one CIDR block exists in this collection+location
            block_exists = any(
                b.collection_id == cidr_collection_id and b.location_name == cidr_location_name
                for b in self.config.cidr_blocks.values()
            )
            if not block_exists:
                return f"InvalidChangeBatch: No CIDR blocks in collection '{cidr_collection_id}' at location '{cidr_location_name}'"

        # --- Value validation ---
        for val in values:
            err = _validate_record_value(rec_type, val)
            if err:
                return f"InvalidChangeBatch: {err}"

        # TXT total length check (G36)
        if rec_type == "TXT":
            total = sum(len(v[1:-1]) for v in values if v.startswith('"') and v.endswith('"'))
            if total > 4000:
                return f"InvalidChangeBatch: Total TXT value length exceeds 4000 characters ({total})"

        # Check MX target not a CNAME (Rule 8)
        if rec_type == "MX":
            for val in values:
                parts = val.split()
                if len(parts) == 2:
                    target = _normalize_name(parts[1])
                    # Check existing records and batch records
                    target_is_cname = any(
                        rs.name == target and rs.type == "CNAME"
                        for rs in existing_records
                    )
                    target_is_cname_batch = (target, "CNAME") in batch_new_names
                    if target_is_cname or target_is_cname_batch:
                        return f"InvalidChangeBatch: MX target '{parts[1]}' is a CNAME (RFC 2181 prohibits this)"

        return None

    # ----------------------------------------------------------
    # Seed data initialization
    # ----------------------------------------------------------

    def _init_seed_data(self) -> None:
        """Initialize the seed data: three predefined hosted zones."""
        now = self._current_iso()

        # 1. example.com. (public)
        zone1_id = self._gen_zone_id()
        zone1 = HostedZone(
            hosted_zone_id=zone1_id,
            name="example.com.",
            caller_reference="seed-example-com",
            comment="Default root domain",
            is_private=False,
            created_at=now,
        )
        self.config.hosted_zones[zone1_id] = zone1
        self._auto_create_ns_soa(zone1)
        zone1.state = "insync"

        # 2. test.example.com. (public)
        zone2_id = self._gen_zone_id()
        zone2 = HostedZone(
            hosted_zone_id=zone2_id,
            name="test.example.com.",
            caller_reference="seed-test-example-com",
            comment="Subdomain test zone",
            is_private=False,
            created_at=now,
        )
        self.config.hosted_zones[zone2_id] = zone2
        self._auto_create_ns_soa(zone2)
        zone2.state = "insync"

        # 3. internal.example.com. (private)
        zone3_id = self._gen_zone_id()
        zone3 = HostedZone(
            hosted_zone_id=zone3_id,
            name="internal.example.com.",
            caller_reference="seed-internal-example-com",
            comment="Internal services",
            is_private=True,
            vpc_id="vpc-default",
            created_at=now,
        )
        self.config.hosted_zones[zone3_id] = zone3
        self._auto_create_ns_soa(zone3)
        zone3.state = "insync"

        # Record caller references
        self.config.caller_references["seed-example-com"] = "hosted_zone"
        self.config.caller_references["seed-test-example-com"] = "hosted_zone"
        self.config.caller_references["seed-internal-example-com"] = "hosted_zone"

    # ==========================================================
    # TOOLS
    # ==========================================================

    # ---------- Zone Operations ----------

    @tool
    def create_hosted_zone(
        self,
        name: str,
        caller_reference: str,
        comment: str = "",
        is_private: bool = False,
        vpc_id: Optional[str] = None,
        delegation_set_id: Optional[str] = None,
    ) -> dict:
        """Creates a new hosted zone for a domain.

        For public zones, auto-creates NS (4 name servers) and SOA records.
        Zone starts in 'pending' state and transitions to 'insync' after propagation.

        Args:
            name: Domain name, e.g. 'example.com'. Max 1024 chars. Cannot be a TLD.
            caller_reference: Unique idempotency token. 1-128 chars.
            comment: Optional description. Max 256 chars.
            is_private: Whether to create a private hosted zone. Default false.
            vpc_id: VPC identifier for private zones. Required if is_private is true.
            delegation_set_id: Optional reusable delegation set ID.

        Returns:
            Dict with 'hosted_zone', 'change_info', and 'delegation_set' keys.

        Raises:
            ValueError: HostedZoneAlreadyExists, InvalidDomainName, TooManyHostedZones,
                       DelegationSetNotReusable, or InvalidInput.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        # Validate caller_reference uniqueness
        if caller_reference in self.config.caller_references:
            raise ValueError(f"HostedZoneAlreadyExists: caller_reference '{caller_reference}' already used")

        # Validate name
        name = name.strip()
        if not name.endswith("."):
            name += "."
        if len(name) > 1024:
            raise ValueError("InvalidDomainName: Domain name exceeds 1024 characters")

        # Check for TLD
        labels = name.rstrip(".").split(".")
        if len(labels) <= 1:
            raise ValueError("InvalidDomainName: Cannot create hosted zone for a TLD")

        # Validate label lengths per RFC 1035
        for label in labels:
            if len(label) > 63:
                raise ValueError(f"InvalidDomainName: Label '{label}' exceeds 63 characters")

        # Check zone limit (500)
        if len(self.config.hosted_zones) >= 500:
            raise ValueError("TooManyHostedZones: Account limit of 500 hosted zones reached")

        # Private zone requires vpc_id
        if is_private and not vpc_id:
            raise ValueError("InvalidInput: Private hosted zones require vpc_id")

        # Check delegation_set_id if provided
        if delegation_set_id is not None:
            # For simplicity, check if delegation set exists (we don't actually model them,
            # so any non-None value that doesn't match a known set is an error)
            if delegation_set_id not in self.config.caller_references:
                raise ValueError(f"DelegationSetNotReusable: delegation set '{delegation_set_id}' not found")

        now = self._current_iso()

        # Create the zone
        zone_id = self._gen_zone_id()
        zone = HostedZone(
            hosted_zone_id=zone_id,
            name=name,
            caller_reference=caller_reference,
            comment=comment,
            is_private=is_private,
            vpc_id=vpc_id,
            state="pending",
            created_at=now,
        )
        self.config.hosted_zones[zone_id] = zone
        self.config.caller_references[caller_reference] = "hosted_zone"

        # Auto-create NS and SOA for public zones
        if not is_private:
            self._auto_create_ns_soa(zone)

        # Create change info
        change_id = self._gen_change_id()
        change = ChangeInfo(
            change_id=change_id,
            status="pending",
            comment=f"Created hosted zone {name}",
            submitted_at=now,
        )
        self.config.changes[change_id] = change
        self.config.pending_zone_changes[zone_id] = change_id

        # Build response
        result = {
            "hosted_zone": zone.model_dump(),
            "change_info": change.model_dump(),
            "delegation_set": {
                "name_servers": list(zone.name_servers),
            },
        }

        self._tick()
        return result

    @tool
    def delete_hosted_zone(self, hosted_zone_id: str) -> dict:
        """Deletes a hosted zone.

        Args:
            hosted_zone_id: ID of the hosted zone to delete.

        Returns:
            Dict with 'change_info' key.

        Raises:
            ValueError: NoSuchHostedZone, HostedZoneNotEmpty, PriorRequestNotComplete.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        zone = self._get_zone(hosted_zone_id)

        # Check for pending changes
        if hosted_zone_id in self.config.pending_zone_changes:
            raise ValueError(f"PriorRequestNotComplete: Another operation is pending for zone '{hosted_zone_id}'")

        # Check that only NS and SOA records exist
        zone_records = self._find_records_for_zone(hosted_zone_id)
        user_records = [rs for rs in zone_records if rs.type not in ("NS", "SOA")]
        if user_records:
            raise ValueError(f"HostedZoneNotEmpty: Zone '{hosted_zone_id}' contains non-NS/SOA records")

        now = self._current_iso()

        # Delete NS and SOA records
        for rs in zone_records:
            del self.config.record_sets[rs.record_set_id]

        # Delete the zone
        del self.config.hosted_zones[hosted_zone_id]

        # Create change info
        change_id = self._gen_change_id()
        change = ChangeInfo(
            change_id=change_id,
            status="insync",
            comment=f"Deleted hosted zone {zone.name}",
            submitted_at=now,
        )
        self.config.changes[change_id] = change

        self._tick()
        return {"change_info": change.model_dump()}

    @tool
    def get_hosted_zone(self, hosted_zone_id: str) -> dict:
        """Retrieves details of a hosted zone.

        Args:
            hosted_zone_id: ID of the hosted zone.

        Returns:
            Dict with 'hosted_zone', 'name_servers', and optionally 'vpc'.

        Raises:
            ValueError: NoSuchHostedZone.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        zone = self._get_zone(hosted_zone_id)

        result = {
            "hosted_zone": zone.model_dump(),
            "name_servers": list(zone.name_servers),
        }
        if zone.is_private and zone.vpc_id:
            result["vpc"] = {"vpc_id": zone.vpc_id}

        self._tick()
        return result

    @tool
    def list_hosted_zones(self, max_items: int = 100, marker: Optional[str] = None) -> dict:
        """Lists hosted zones for the account.

        Args:
            max_items: Maximum number of zones to return. Default 100.
            marker: Pagination marker from previous response.

        Returns:
            Dict with 'hosted_zones' list, 'is_truncated' bool, and optionally 'next_marker'.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        # Sort zones by ID deterministically
        sorted_zones = sorted(self.config.hosted_zones.values(), key=lambda z: z.hosted_zone_id)

        start_idx = 0
        if marker:
            for i, z in enumerate(sorted_zones):
                if z.hosted_zone_id == marker:
                    start_idx = i + 1
                    break

        end_idx = start_idx + max_items
        page = sorted_zones[start_idx:end_idx]
        is_truncated = end_idx < len(sorted_zones)

        result = {
            "hosted_zones": [z.model_dump() for z in page],
            "is_truncated": is_truncated,
        }
        if is_truncated:
            result["next_marker"] = page[-1].hosted_zone_id if page else sorted_zones[end_idx].hosted_zone_id

        self._tick()
        return result

    # ---------- Record Set Operations ----------

    @tool
    def change_resource_record_sets(
        self,
        hosted_zone_id: str,
        changes: list,
        comment: str = "",
    ) -> dict:
        """Performs a transactional batch of changes (CREATE, DELETE, UPSERT)
        to resource record sets in a hosted zone. All changes succeed or none.

        Args:
            hosted_zone_id: ID of the hosted zone.
            changes: List of change dicts, each with 'action' (CREATE, DELETE, UPSERT)
                    and 'record_set' (dict with record fields).
            comment: Optional batch comment. Max 256 chars.

        Returns:
            Dict with 'change_info' key.

        Raises:
            ValueError: NoSuchHostedZone, InvalidChangeBatch, NoSuchHealthCheck,
                       PriorRequestNotComplete, InvalidInput.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        zone = self._get_zone(hosted_zone_id)

        # Check for pending changes on this zone (G21, G29)
        if hosted_zone_id in self.config.pending_zone_changes:
            pending_change_id = self.config.pending_zone_changes[hosted_zone_id]
            pending = self.config.changes.get(pending_change_id)
            if pending and pending.status == "pending":
                raise ValueError(f"PriorRequestNotComplete: Another change is pending for zone '{hosted_zone_id}'")
            else:
                # Clean up stale pending entry
                del self.config.pending_zone_changes[hosted_zone_id]

        # Check zone state (G29)
        if zone.state == "pending":
            raise ValueError(f"PriorRequestNotComplete: Zone '{hosted_zone_id}' is still pending propagation")

        # Validate batch size limits (G25, G26)
        total_elements = 0
        total_chars = 0
        for chg in changes:
            action = chg.get("action", "").upper()
            rs = chg.get("record_set", {})
            vals = rs.get("values", [])
            multiplier = 2 if action == "UPSERT" else 1
            total_elements += multiplier * max(len(vals), 1)
            for v in vals:
                total_chars += multiplier * len(v)
        if total_elements > 1000:
            raise ValueError(f"InvalidChangeBatch: Batch exceeds 1000 ResourceRecord elements ({total_elements})")
        if total_chars > 32000:
            raise ValueError(f"InvalidChangeBatch: Batch exceeds 32000 total Value characters ({total_chars})")

        # --- Phase 1: Validate all changes independently ---
        existing_records = self._find_records_for_zone(hosted_zone_id)
        zone_name = zone.name

        # Build batch_new_names set for cross-record validation
        batch_new_names = set()
        for chg in changes:
            action = chg.get("action", "").upper()
            rs = chg.get("record_set", {})
            rname = _normalize_name(rs.get("name", ""))
            rtype = rs.get("type", "")
            if action in ("CREATE", "UPSERT"):
                batch_new_names.add((rname, rtype))

        errors = []
        for i, chg in enumerate(changes):
            action = chg.get("action", "").upper()
            if action not in ("CREATE", "DELETE", "UPSERT"):
                errors.append(f"Invalid action '{action}' at index {i}")
                continue
            rs = chg.get("record_set", {})
            if not isinstance(rs, dict):
                errors.append(f"Invalid record_set at index {i}")
                continue

            rname = _normalize_name(rs.get("name", ""))
            rtype = rs.get("type", "")
            sid = rs.get("set_identifier")
            rpolicy = rs.get("routing_policy", "simple")

            # Validate the spec
            spec_err = self._validate_record_set_spec(rs, zone, existing_records, changes, batch_new_names)
            if spec_err:
                errors.append(spec_err)
                continue

            # Check for duplicates within the batch
            if action == "CREATE":
                existing = self._find_record_by_name_type_identifier(hosted_zone_id, rname, rtype, sid)
                if existing:
                    errors.append(f"InvalidChangeBatch: Record '{rname}' type '{rtype}' already exists (set_identifier='{sid}')")
                    continue

            if action == "DELETE":
                existing = self._find_record_by_name_type_identifier(hosted_zone_id, rname, rtype, sid)
                if not existing:
                    errors.append(f"InvalidChangeBatch: Record '{rname}' type '{rtype}' (set_identifier='{sid}') not found")
                    continue

        if errors:
            raise ValueError("InvalidChangeBatch: " + "; ".join(errors))

        # --- Phase 2: Apply all changes transactionally ---
        now = self._current_iso()
        affected_record_ids = []

        for chg in changes:
            action = chg["action"].upper()
            rs = chg["record_set"]
            rname = _normalize_name(rs.get("name", ""))
            rtype = rs.get("type", "")
            sid = rs.get("set_identifier")
            rpolicy = rs.get("routing_policy", "simple")

            if action in ("CREATE", "UPSERT"):
                existing = self._find_record_by_name_type_identifier(hosted_zone_id, rname, rtype, sid)
                if existing and action == "UPSERT":
                    # Update existing record
                    if "ttl" in rs:
                        existing.ttl = rs["ttl"]
                    if "values" in rs:
                        existing.values = rs["values"]
                    if "weight" in rs:
                        existing.weight = rs.get("weight")
                    if "health_check_id" in rs:
                        existing.health_check_id = rs.get("health_check_id")
                    # Update other mutable fields
                    for field in ("set_identifier", "routing_policy", "failover_mode",
                                  "geo_continent", "geo_country", "geo_subdivision",
                                  "geo_region", "geo_bias", "geo_coordinates",
                                  "cidr_collection_id", "cidr_location_name",
                                  "is_alias", "alias_target_hosted_zone_id",
                                  "alias_target_dns_name", "evaluate_target_health",
                                  "multi_value_answer"):
                        if field in rs:
                            setattr(existing, field, rs[field])
                    affected_record_ids.append(existing.record_set_id)
                elif existing and action == "CREATE":
                    # Should not happen due to validation, but safety check
                    pass
                else:
                    # Create new record
                    rid = self._gen_record_id()
                    new_record = ResourceRecordSet(
                        record_set_id=rid,
                        hosted_zone_id=hosted_zone_id,
                        name=rname,
                        type=rtype,
                        ttl=rs.get("ttl", 300),
                        values=rs.get("values", []),
                        set_identifier=sid,
                        routing_policy=rpolicy,
                        weight=rs.get("weight"),
                        failover_mode=rs.get("failover_mode"),
                        geo_continent=rs.get("geo_continent"),
                        geo_country=rs.get("geo_country"),
                        geo_subdivision=rs.get("geo_subdivision"),
                        geo_region=rs.get("geo_region"),
                        geo_bias=rs.get("geo_bias", 0),
                        geo_coordinates=rs.get("geo_coordinates"),
                        cidr_collection_id=rs.get("cidr_collection_id"),
                        cidr_location_name=rs.get("cidr_location_name"),
                        is_alias=rs.get("is_alias", False),
                        alias_target_hosted_zone_id=rs.get("alias_target_hosted_zone_id"),
                        alias_target_dns_name=rs.get("alias_target_dns_name"),
                        evaluate_target_health=rs.get("evaluate_target_health", False),
                        multi_value_answer=rs.get("multi_value_answer", False),
                        health_check_id=rs.get("health_check_id"),
                        created_at=now,
                    )
                    self.config.record_sets[rid] = new_record
                    affected_record_ids.append(rid)

            elif action == "DELETE":
                existing = self._find_record_by_name_type_identifier(hosted_zone_id, rname, rtype, sid)
                if existing:
                    # Cannot delete NS or SOA records
                    if existing.type in ("NS", "SOA"):
                        raise ValueError(f"InvalidChangeBatch: Cannot delete {existing.type} record")
                    del self.config.record_sets[existing.record_set_id]
                    affected_record_ids.append(existing.record_set_id)

        # Update record set count on zone
        zone_records = self._find_records_for_zone(hosted_zone_id)
        zone.resource_record_set_count = len(zone_records)

        # Create change info
        change_id = self._gen_change_id()
        change = ChangeInfo(
            change_id=change_id,
            status="pending",
            comment=comment[:256] if comment else "",
            submitted_at=now,
        )
        self.config.changes[change_id] = change
        self.config.pending_zone_changes[hosted_zone_id] = change_id

        self._tick()
        return {"change_info": change.model_dump()}

    @tool
    def list_resource_record_sets(
        self,
        hosted_zone_id: str,
        max_items: int = 100,
        start_record_name: Optional[str] = None,
        start_record_type: Optional[str] = None,
        start_record_identifier: Optional[str] = None,
    ) -> dict:
        """Lists resource record sets in a hosted zone.

        Args:
            hosted_zone_id: ID of the hosted zone.
            max_items: Maximum number of records to return. Default 100.
            start_record_name: Record name to start from for pagination.
            start_record_type: Record type to start from.
            start_record_identifier: SetIdentifier to start from.

        Returns:
            Dict with 'resource_record_sets' list, 'is_truncated' bool, and optionally 'next_marker'.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        zone = self._get_zone(hosted_zone_id)
        records = self._find_records_for_zone(hosted_zone_id)

        # Sort deterministically by name, type, set_identifier, then ID
        def sort_key(rs):
            return (rs.name, rs.type, rs.set_identifier or "", rs.record_set_id)

        records.sort(key=sort_key)

        start_idx = 0
        if start_record_name:
            for i, rs in enumerate(records):
                if rs.name == start_record_name:
                    if start_record_type and rs.type != start_record_type:
                        continue
                    if start_record_identifier and rs.set_identifier != start_record_identifier:
                        continue
                    start_idx = i + 1
                    break

        end_idx = start_idx + max_items
        page = records[start_idx:end_idx]
        is_truncated = end_idx < len(records)

        result = {
            "resource_record_sets": [rs.model_dump() for rs in page],
            "is_truncated": is_truncated,
        }
        if is_truncated and page:
            result["next_record_name"] = page[-1].name
            result["next_record_type"] = page[-1].type
            if page[-1].set_identifier:
                result["next_record_identifier"] = page[-1].set_identifier

        self._tick()
        return result

    # ---------- Health Check Operations ----------

    @tool
    def create_health_check(
        self,
        caller_reference: str,
        type: str,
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
        regions: Optional[list] = None,
        insufficient_data_health_status: str = "LastKnownStatus",
        health_threshold: Optional[int] = None,
        child_health_checks: Optional[list] = None,
        cloudwatch_alarm_name: Optional[str] = None,
        cloudwatch_alarm_region: Optional[str] = None,
    ) -> dict:
        """Creates a health check.

        Args:
            caller_reference: Unique idempotency token. 1-64 chars.
            type: Health check type: HTTP, HTTPS, HTTP_STR_MATCH, HTTPS_STR_MATCH,
                  TCP, CLOUDWATCH_METRIC, or CALCULATED.
            ip_address: IPv4 address of endpoint.
            fully_qualified_domain_name: Domain name of endpoint. Max 255 chars.
            port: Endpoint port. Default depends on type (80 for HTTP, 443 for HTTPS).
            resource_path: Path for HTTP/HTTPS checks. Must start with '/'. Default '/'.
            search_string: String to search in response body for HTTP[S]_STR_MATCH types.
            request_interval: Seconds between checks: 10 or 30. Default 30.
            failure_threshold: Consecutive failures to mark unhealthy. 1-10. Default 3.
            measure_latency: Record latency data. Default false.
            inverted: Invert pass/fail. Default false.
            disabled: Start disabled. Default false.
            enable_sni: Enable SNI for HTTPS. Default true.
            regions: Health checker regions (max 8).
            insufficient_data_health_status: Fallback status: Healthy, Unhealthy, LastKnownStatus.
            health_threshold: For CALCULATED type: number of children that must be healthy.
            child_health_checks: For CALCULATED type: list of child health check IDs.
            cloudwatch_alarm_name: For CLOUDWATCH_METRIC type: CloudWatch alarm name.
            cloudwatch_alarm_region: For CLOUDWATCH_METRIC type: CloudWatch alarm region.

        Returns:
            Dict with 'health_check' key containing the created HealthCheck.

        Raises:
            ValueError: HealthCheckAlreadyExists, TooManyHealthChecks, InvalidInput.
        """
        self._propagate_changes()
        self._check_api_rate_limit()
        self._check_health_check_rate()

        # Check caller_reference uniqueness
        if caller_reference in self.config.caller_references:
            raise ValueError(f"HealthCheckAlreadyExists: caller_reference '{caller_reference}' already used")

        # Check account limit (200)
        if len(self.config.health_checks) >= 200:
            raise ValueError("TooManyHealthChecks: Account limit of 200 health checks reached")

        if regions is None:
            regions = []
        if child_health_checks is None:
            child_health_checks = []

        # Validate health check type
        valid_types = {"HTTP", "HTTPS", "HTTP_STR_MATCH", "HTTPS_STR_MATCH", "TCP", "CLOUDWATCH_METRIC", "CALCULATED"}
        if type not in valid_types:
            raise ValueError(f"InvalidInput: Unsupported health check type '{type}'")

        # Validate request_interval
        if request_interval not in (10, 30):
            raise ValueError("InvalidInput: request_interval must be 10 or 30")

        # Validate regions
        if len(regions) > 8:
            raise ValueError("InvalidInput: At most 8 health checker regions allowed")
        for r in regions:
            if r not in _VALID_HEALTH_CHECK_REGIONS:
                raise ValueError(f"InvalidInput: Invalid health checker region '{r}'")

        # Validate port defaults
        if port is None:
            if type in ("HTTP", "HTTP_STR_MATCH"):
                port = 80
            elif type in ("HTTPS", "HTTPS_STR_MATCH"):
                port = 443
            # TCP, CLOUDWATCH_METRIC, CALCULATED may have port null

        # IP/FQDN validation for HTTP/HTTPS/TCP types
        http_types = {"HTTP", "HTTPS", "HTTP_STR_MATCH", "HTTPS_STR_MATCH", "TCP"}
        if type in http_types:
            if not ip_address and not fully_qualified_domain_name:
                raise ValueError("InvalidInput: HTTP/HTTPS/TCP health checks require ip_address or fully_qualified_domain_name")

        # CLOUDWATCH_METRIC validation
        if type == "CLOUDWATCH_METRIC":
            if not cloudwatch_alarm_name or not cloudwatch_alarm_region:
                raise ValueError("InvalidInput: CLOUDWATCH_METRIC health checks require cloudwatch_alarm_name and cloudwatch_alarm_region")

        # CALCULATED validation (G22)
        if type == "CALCULATED":
            if not child_health_checks:
                raise ValueError("InvalidInput: CALCULATED health checks require child_health_checks")
            if len(child_health_checks) > 255:
                raise ValueError("InvalidInput: At most 255 child health checks allowed")
            if health_threshold is None:
                health_threshold = len(child_health_checks)
            # Validate all children exist
            for child_id in child_health_checks:
                if child_id not in self.config.health_checks:
                    raise ValueError(f"InvalidInput: Child health check '{child_id}' not found")
            # Check circular dependencies (G22)
            if self._has_circular_dependency(child_health_checks):
                raise ValueError("InvalidInput: Circular dependency detected in CALCULATED health checks")

        now = self._current_iso()
        hc_id = self._gen_health_check_id()

        health_check = HealthCheck(
            health_check_id=hc_id,
            caller_reference=caller_reference,
            type=type,
            ip_address=ip_address,
            fully_qualified_domain_name=fully_qualified_domain_name,
            port=port,
            resource_path=resource_path,
            search_string=search_string,
            request_interval=request_interval,
            failure_threshold=failure_threshold,
            measure_latency=measure_latency,
            inverted=inverted,
            disabled=disabled,
            enable_sni=enable_sni,
            regions=regions,
            insufficient_data_health_status=insufficient_data_health_status,
            health_threshold=health_threshold,
            child_health_checks=child_health_checks,
            cloudwatch_alarm_name=cloudwatch_alarm_name,
            cloudwatch_alarm_region=cloudwatch_alarm_region,
            version=1,
            created_at=now,
        )
        self.config.health_checks[hc_id] = health_check
        self.config.caller_references[caller_reference] = "health_check"
        self._record_health_check_creation()

        self._tick()
        return {"health_check": health_check.model_dump()}

    def _has_circular_dependency(self, child_ids: List[str], visited: Optional[set] = None) -> bool:
        """Check if there's a circular dependency in CALCULATED health checks."""
        if visited is None:
            visited = set()
        for child_id in child_ids:
            child = self.config.health_checks.get(child_id)
            if child and child.type == "CALCULATED":
                for grandchild_id in child.child_health_checks:
                    if grandchild_id in visited:
                        return True
                    visited.add(grandchild_id)
                    if self._has_circular_dependency(child.child_health_checks, visited):
                        return True
        return False

    @tool
    def update_health_check(
        self,
        health_check_id: str,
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
        regions: Optional[list] = None,
        insufficient_data_health_status: Optional[str] = None,
        health_threshold: Optional[int] = None,
        child_health_checks: Optional[list] = None,
        cloudwatch_alarm_name: Optional[str] = None,
        cloudwatch_alarm_region: Optional[str] = None,
    ) -> dict:
        """Updates mutable settings of an existing health check.

        Only provided fields are updated. Increments version.
        Cannot change the 'type' field.

        Args:
            health_check_id: ID of health check to update.
            ip_address: Updated IPv4 address of the endpoint.
            fully_qualified_domain_name: Updated domain name of the endpoint.
            port: Updated endpoint port (1-65535).
            resource_path: Updated path for HTTP/HTTPS checks (starts with '/').
            search_string: Updated string to search in response body.
            request_interval: Updated interval in seconds (10 or 30).
            failure_threshold: Updated consecutive failures threshold (1-10).
            measure_latency: Whether to record latency data.
            inverted: Whether to invert pass/fail status.
            disabled: Whether to disable the health check.
            enable_sni: Whether to enable SNI for HTTPS checks.
            regions: Updated list of health checker regions (max 8).
            insufficient_data_health_status: Fallback status when insufficient data.
            health_threshold: For CALCULATED type: number of children that must be healthy.
            child_health_checks: For CALCULATED type: updated list of child health check IDs.
            cloudwatch_alarm_name: For CLOUDWATCH_METRIC type: updated alarm name.
            cloudwatch_alarm_region: For CLOUDWATCH_METRIC type: updated alarm region.

        Returns:
            Dict with 'health_check' key containing the updated HealthCheck.

        Raises:
            ValueError: NoSuchHealthCheck, InvalidInput.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        hc = self.config.health_checks.get(health_check_id)
        if hc is None:
            raise ValueError(f"NoSuchHealthCheck: health check '{health_check_id}' not found")

        # Cannot change type (G38)
        # We don't allow type to be passed, so it's implicitly preserved

        updates = {}
        if ip_address is not None:
            updates["ip_address"] = ip_address
        if fully_qualified_domain_name is not None:
            updates["fully_qualified_domain_name"] = fully_qualified_domain_name
        if port is not None:
            if not 1 <= port <= 65535:
                raise ValueError("InvalidInput: Port must be 1-65535")
            updates["port"] = port
        if resource_path is not None:
            if not resource_path.startswith("/"):
                raise ValueError("InvalidInput: resource_path must start with '/'")
            updates["resource_path"] = resource_path
        if search_string is not None:
            updates["search_string"] = search_string
        if request_interval is not None:
            if request_interval not in (10, 30):
                raise ValueError("InvalidInput: request_interval must be 10 or 30")
            updates["request_interval"] = request_interval
        if failure_threshold is not None:
            if not 1 <= failure_threshold <= 10:
                raise ValueError("InvalidInput: failure_threshold must be 1-10")
            updates["failure_threshold"] = failure_threshold
        if measure_latency is not None:
            updates["measure_latency"] = measure_latency
        if inverted is not None:
            updates["inverted"] = inverted
        if disabled is not None:
            updates["disabled"] = disabled
        if enable_sni is not None:
            updates["enable_sni"] = enable_sni
        if regions is not None:
            if len(regions) > 8:
                raise ValueError("InvalidInput: At most 8 health checker regions allowed")
            for r in regions:
                if r not in _VALID_HEALTH_CHECK_REGIONS:
                    raise ValueError(f"InvalidInput: Invalid health checker region '{r}'")
            updates["regions"] = regions
        if insufficient_data_health_status is not None:
            if insufficient_data_health_status not in ("Healthy", "Unhealthy", "LastKnownStatus"):
                raise ValueError("InvalidInput: insufficient_data_health_status must be Healthy, Unhealthy, or LastKnownStatus")
            updates["insufficient_data_health_status"] = insufficient_data_health_status
        if health_threshold is not None:
            updates["health_threshold"] = health_threshold
        if child_health_checks is not None:
            if len(child_health_checks) > 255:
                raise ValueError("InvalidInput: At most 255 child health checks allowed")
            for child_id in child_health_checks:
                if child_id not in self.config.health_checks:
                    raise ValueError(f"InvalidInput: Child health check '{child_id}' not found")
            updates["child_health_checks"] = child_health_checks
            if self._has_circular_dependency(child_health_checks):
                raise ValueError("InvalidInput: Circular dependency detected in CALCULATED health checks")
        if cloudwatch_alarm_name is not None:
            updates["cloudwatch_alarm_name"] = cloudwatch_alarm_name
        if cloudwatch_alarm_region is not None:
            updates["cloudwatch_alarm_region"] = cloudwatch_alarm_region

        for key, val in updates.items():
            setattr(hc, key, val)
        hc.version += 1

        self._tick()
        return {"health_check": hc.model_dump()}

    @tool
    def delete_health_check(self, health_check_id: str) -> dict:
        """Deletes a health check.

        Args:
            health_check_id: ID of health check to delete.

        Returns:
            Empty dict on success.

        Raises:
            ValueError: NoSuchHealthCheck, HealthCheckInUse.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        hc = self.config.health_checks.get(health_check_id)
        if hc is None:
            raise ValueError(f"NoSuchHealthCheck: health check '{health_check_id}' not found")

        # Check if referenced by any record set (G20)
        for rs in self.config.record_sets.values():
            if rs.health_check_id == health_check_id:
                raise ValueError(f"HealthCheckInUse: health check '{health_check_id}' is referenced by record set '{rs.record_set_id}'")

        del self.config.health_checks[health_check_id]

        self._tick()
        return {}

    @tool
    def get_health_check_status(self, health_check_id: str) -> dict:
        """Returns health check status observations per health checker region.

        Args:
            health_check_id: ID of health check.

        Returns:
            Dict with 'health_check_observations' list.

        Raises:
            ValueError: NoSuchHealthCheck, InvalidInput (if CALCULATED type).
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        hc = self.config.health_checks.get(health_check_id)
        if hc is None:
            raise ValueError(f"NoSuchHealthCheck: health check '{health_check_id}' not found")

        if hc.type == "CALCULATED":
            raise ValueError("InvalidInput: get_health_check_status is not supported for CALCULATED health checks")

        # Return simulated observations
        now = self._current_iso()
        obs_regions = hc.regions if hc.regions else ["us-east-1"]
        observations = []
        for region in obs_regions:
            observations.append({
                "ip_address": hc.ip_address or "0.0.0.0",
                "region": region,
                "status": "Success" if not hc.disabled else "Failure",
                "checked_time": now,
            })

        self._tick()
        return {"health_check_observations": observations}

    @tool
    def list_health_checks(self, max_items: int = 100, marker: Optional[str] = None) -> dict:
        """Lists health checks for the account.

        Args:
            max_items: Maximum results. Default 100.
            marker: Pagination marker.

        Returns:
            Dict with 'health_checks' list, 'is_truncated' bool, and optionally 'next_marker'.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        sorted_hcs = sorted(self.config.health_checks.values(), key=lambda h: h.health_check_id)

        start_idx = 0
        if marker:
            for i, h in enumerate(sorted_hcs):
                if h.health_check_id == marker:
                    start_idx = i + 1
                    break

        end_idx = start_idx + max_items
        page = sorted_hcs[start_idx:end_idx]
        is_truncated = end_idx < len(sorted_hcs)

        result = {
            "health_checks": [h.model_dump() for h in page],
            "is_truncated": is_truncated,
        }
        if is_truncated and page:
            result["next_marker"] = page[-1].health_check_id

        self._tick()
        return result

    # ---------- DNSSEC Operations ----------

    @tool
    def enable_hosted_zone_dnssec(self, hosted_zone_id: str) -> dict:
        """Enables DNSSEC signing on a hosted zone.

        Args:
            hosted_zone_id: ID of the hosted zone.

        Returns:
            Dict with 'change_info' key.

        Raises:
            ValueError: NoSuchHostedZone, DNSSECNotFound,
                       KeySigningKeyWithActiveStatusNotFound,
                       HostedZonePartiallyDelegated, InvalidKeySigningKeyStatus.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        zone = self._get_zone(hosted_zone_id)

        # Check for KSKs (G17)
        zone_ksks = [k for k in self.config.key_signing_keys.values() if k.hosted_zone_id == hosted_zone_id]
        if not zone_ksks:
            raise ValueError("DNSSECNotFound: No key signing keys found for this hosted zone")

        # Check for active KSK (G18)
        has_active = any(k.status == "active" for k in zone_ksks)
        if not has_active:
            raise ValueError("KeySigningKeyWithActiveStatusNotFound: No active key signing key found")

        # Check for failed KSKs
        has_failed = any(k.status == "internal_failure" for k in zone_ksks)
        if has_failed:
            raise ValueError("InvalidKeySigningKeyStatus: A key signing key is in internal_failure state")

        # Check name servers (G19)
        if zone.name_servers:
            # Check that name servers are Route53 name servers
            for ns in zone.name_servers:
                if not any(route53_ns in ns for route53_ns in ["awsdns-"]):
                    raise ValueError("HostedZonePartiallyDelegated: Zone uses non-Route53 name servers")

        now = self._current_iso()
        zone.dnssec_enabled = True

        change_id = self._gen_change_id()
        change = ChangeInfo(
            change_id=change_id,
            status="pending",
            comment=f"Enabled DNSSEC for zone {zone.name}",
            submitted_at=now,
        )
        self.config.changes[change_id] = change

        self._tick()
        return {"change_info": change.model_dump()}

    @tool
    def disable_hosted_zone_dnssec(self, hosted_zone_id: str) -> dict:
        """Disables DNSSEC signing on a hosted zone. Does not delete KSKs.

        Args:
            hosted_zone_id: ID of the hosted zone.

        Returns:
            Dict with 'change_info' key.

        Raises:
            ValueError: NoSuchHostedZone.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        zone = self._get_zone(hosted_zone_id)

        now = self._current_iso()
        zone.dnssec_enabled = False

        change_id = self._gen_change_id()
        change = ChangeInfo(
            change_id=change_id,
            status="pending",
            comment=f"Disabled DNSSEC for zone {zone.name}",
            submitted_at=now,
        )
        self.config.changes[change_id] = change

        self._tick()
        return {"change_info": change.model_dump()}

    @tool
    def create_key_signing_key(
        self,
        hosted_zone_id: str,
        name: str,
        key_algorithm: int = 13,
    ) -> dict:
        """Creates a new Key Signing Key (KSK) for DNSSEC in a hosted zone.

        Args:
            hosted_zone_id: ID of the hosted zone.
            name: KSK name. 3-128 chars, alphanumeric + hyphens.
            key_algorithm: DNSSEC algorithm: 13 (ECC) or 8 (RSA). Default 13.

        Returns:
            Dict with 'key_signing_key' and 'change_info' keys.

        Raises:
            ValueError: TooManyKeySigningKeys, InvalidArgument, NoSuchHostedZone.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        zone = self._get_zone(hosted_zone_id)

        # Validate name
        if len(name) < 3 or len(name) > 128:
            raise ValueError("InvalidArgument: KSK name must be 3-128 characters")
        if not re.match(r'^[a-zA-Z0-9\-]+$', name):
            raise ValueError("InvalidArgument: KSK name must be alphanumeric with hyphens")

        # Validate algorithm
        if key_algorithm not in (8, 13):
            raise ValueError("InvalidArgument: key_algorithm must be 8 (RSA) or 13 (ECC)")

        # Max 2 KSKs per zone (G14)
        zone_ksks = [k for k in self.config.key_signing_keys.values() if k.hosted_zone_id == hosted_zone_id]
        if len(zone_ksks) >= 2:
            raise ValueError("TooManyKeySigningKeys: Maximum of 2 key signing keys per hosted zone")

        now = self._current_iso()
        ksk_id = self._gen_ksk_id()

        ksk = KeySigningKey(
            key_signing_key_id=ksk_id,
            hosted_zone_id=hosted_zone_id,
            name=name,
            status="active",
            key_algorithm=key_algorithm,
            created_at=now,
        )
        self.config.key_signing_keys[ksk_id] = ksk

        change_id = self._gen_change_id()
        change = ChangeInfo(
            change_id=change_id,
            status="pending",
            comment=f"Created KSK '{name}' for zone {zone.name}",
            submitted_at=now,
        )
        self.config.changes[change_id] = change

        self._tick()
        return {
            "key_signing_key": ksk.model_dump(),
            "change_info": change.model_dump(),
        }

    @tool
    def deactivate_key_signing_key(
        self,
        hosted_zone_id: str,
        key_signing_key_id: str,
    ) -> dict:
        """Deactivates a KSK: changes status from 'active' to 'inactive'.

        Args:
            hosted_zone_id: ID of the hosted zone.
            key_signing_key_id: ID of the KSK to deactivate.

        Returns:
            Empty dict on success.

        Raises:
            ValueError: InvalidKeySigningKeyStatus if not active.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        ksk = self.config.key_signing_keys.get(key_signing_key_id)
        if ksk is None:
            raise ValueError(f"NoSuchKeySigningKey: KSK '{key_signing_key_id}' not found")

        if ksk.hosted_zone_id != hosted_zone_id:
            raise ValueError(f"InvalidInput: KSK '{key_signing_key_id}' does not belong to zone '{hosted_zone_id}'")

        if ksk.status != "active":
            raise ValueError(f"InvalidKeySigningKeyStatus: KSK '{key_signing_key_id}' is not active (status: {ksk.status})")

        ksk.status = "inactive"

        self._tick()
        return {}

    @tool
    def delete_key_signing_key(
        self,
        hosted_zone_id: str,
        key_signing_key_id: str,
    ) -> dict:
        """Deletes a KSK. Must be in 'inactive' status first.

        Args:
            hosted_zone_id: ID of the hosted zone.
            key_signing_key_id: ID of the KSK to delete.

        Returns:
            Empty dict on success.

        Raises:
            ValueError: InvalidKeySigningKeyStatus if active (G15, G16).
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        ksk = self.config.key_signing_keys.get(key_signing_key_id)
        if ksk is None:
            raise ValueError(f"NoSuchKeySigningKey: KSK '{key_signing_key_id}' not found")

        if ksk.hosted_zone_id != hosted_zone_id:
            raise ValueError(f"InvalidInput: KSK '{key_signing_key_id}' does not belong to zone '{hosted_zone_id}'")

        if ksk.status == "active":
            raise ValueError(f"InvalidKeySigningKeyStatus: KSK '{key_signing_key_id}' is still active; deactivate it first")

        if ksk.status == "inactive":
            del self.config.key_signing_keys[key_signing_key_id]
            self._tick()
            return {}

        # Other statuses can't be deleted
        raise ValueError(f"InvalidKeySigningKeyStatus: KSK '{key_signing_key_id}' cannot be deleted (status: {ksk.status})")

    # ---------- CIDR Collection Operations ----------

    @tool
    def create_cidr_collection(self, name: str) -> dict:
        """Creates a CIDR collection for IP-based routing.

        Args:
            name: Collection name. 1-64 characters.

        Returns:
            Dict with 'cidr_collection' key.

        Raises:
            ValueError: TooManyCidrCollections (limit 5).
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        if len(self.config.cidr_collections) >= 5:
            raise ValueError("TooManyCidrCollections: Account limit of 5 CIDR collections reached")

        if len(name) < 1 or len(name) > 64:
            raise ValueError("InvalidInput: Collection name must be 1-64 characters")

        now = self._current_iso()
        col_id = self._gen_collection_id()

        collection = CidrCollection(
            collection_id=col_id,
            name=name,
            created_at=now,
        )
        self.config.cidr_collections[col_id] = collection

        self._tick()
        return {"cidr_collection": collection.model_dump()}

    @tool
    def change_cidr_collection(
        self,
        collection_id: str,
        changes: list,
    ) -> dict:
        """Adds or removes CIDR blocks in a CIDR collection.

        Args:
            collection_id: ID of the collection to modify.
            changes: List of change dicts, each with:
                    - action (str): 'PUT' or 'DELETE_IF_EXISTS'
                    - location_name (str): Location name
                    - cidr_list (list): List of CIDR strings

        Returns:
            Dict with 'cidr_collection' key.

        Raises:
            ValueError: CidrCollectionVersionMismatch, TooManyCidrBlocks, InvalidInput.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        collection = self.config.cidr_collections.get(collection_id)
        if collection is None:
            raise ValueError(f"NoSuchCidrCollection: CIDR collection '{collection_id}' not found")

        current_blocks = [b for b in self.config.cidr_blocks.values() if b.collection_id == collection_id]

        for chg in changes:
            action = chg.get("action", "").upper()
            location_name = chg.get("location_name", "")
            cidr_list = chg.get("cidr_list", [])

            if action == "PUT":
                for cidr in cidr_list:
                    if not _is_valid_cidr(cidr):
                        raise ValueError(f"InvalidInput: Invalid CIDR notation: {cidr}")
                    # Check max 1000 blocks
                    if len([b for b in self.config.cidr_blocks.values() if b.collection_id == collection_id]) >= 1000:
                        raise ValueError("TooManyCidrBlocks: Maximum of 1000 CIDR blocks per collection")
                    block_id = self._gen_block_id()
                    block = CidrBlock(
                        block_id=block_id,
                        collection_id=collection_id,
                        location_name=location_name,
                        cidr=cidr,
                    )
                    self.config.cidr_blocks[block_id] = block

            elif action == "DELETE_IF_EXISTS":
                for cidr in cidr_list:
                    to_delete = [
                        b for b in self.config.cidr_blocks.values()
                        if b.collection_id == collection_id
                        and b.location_name == location_name
                        and b.cidr == cidr
                    ]
                    for b in to_delete:
                        del self.config.cidr_blocks[b.block_id]

            else:
                raise ValueError(f"InvalidInput: Unsupported action '{action}'")

        self._tick()
        return {"cidr_collection": collection.model_dump()}

    @tool
    def list_cidr_collections(self, max_items: int = 100) -> dict:
        """Lists CIDR collections for the account.

        Args:
            max_items: Maximum results. Default 100.

        Returns:
            Dict with 'cidr_collections' list.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        sorted_cols = sorted(self.config.cidr_collections.values(), key=lambda c: c.collection_id)
        page = sorted_cols[:max_items]

        self._tick()
        return {"cidr_collections": [c.model_dump() for c in page]}

    # ---------- Change/Status Operations ----------

    @tool
    def get_change(self, change_id: str) -> dict:
        """Retrieves the status of a change batch.

        Args:
            change_id: Change ID (format '/change/C1PA6795UKMFR9').

        Returns:
            Dict with 'change_info' key.
        """
        self._propagate_changes()
        self._check_api_rate_limit()

        change = self.config.changes.get(change_id)
        if change is None:
            raise ValueError(f"NoSuchChange: change '{change_id}' not found")

        self._tick()
        return {"change_info": change.model_dump()}


TOOL_CLASS = DnsManager
