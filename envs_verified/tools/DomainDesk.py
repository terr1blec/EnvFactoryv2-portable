"""DomainDesk: Blue Heron Web Studio's read-only public-registry lookup desk."""

from __future__ import annotations

import ipaddress
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/registry",
        "/documentation_versions",
        "/pin_seq",
        "/domain_read_seq",
        "/network_read_seq",
        "/check_seq",
    ],
    "collections": {},
}

RDAP_STATUS_CODES: List[str] = [
    "active",
    "client delete prohibited",
    "client transfer prohibited",
    "client update prohibited",
    "client hold",
    "server delete prohibited",
    "server transfer prohibited",
    "server update prohibited",
    "server hold",
    "pending create",
    "pending delete",
    "pending renew",
    "pending transfer",
    "pending update",
    "redemption period",
    "inactive",
    "ok",
]

STATUS_FINDING_VALUES: List[str] = [
    "update_prohibited",
    "name_on_hold",
    "deletion_path",
    "name_not_published",
]

VOID_REASONS: List[str] = [
    "wrong_hostname",
    "wrong_instant",
    "wrong_source",
    "issued_in_error",
]

READ_PURPOSES: List[str] = ["pre_change", "standing", "post_change"]
READ_OUTCOMES: List[str] = ["found", "not_found", "error"]
CONFIRMATIONS: List[str] = ["match", "mismatch", "unavailable"]
GUIDE_STATES: List[str] = ["current", "withdrawn", "superseded"]


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


_LABEL_PATTERN = re.compile(r"[a-z0-9-]+")
_TLD_PATTERN = re.compile(r"[a-z]{2,63}")


def _valid_hostname(value: str) -> bool:
    if len(value) < 4 or len(value) > 253 or value.endswith("."):
        return False
    labels = value.split(".")
    if len(labels) < 2:
        return False
    for label in labels:
        if not label or len(label) > 63:
            return False
        if label[0] == "-" or label[-1] == "-":
            return False
        if _LABEL_PATTERN.fullmatch(label) is None:
            return False
    return _TLD_PATTERN.fullmatch(labels[-1]) is not None


class RdapError(BaseModel):
    """An RFC 9083 error body returned by the public RDAP service."""

    errorCode: int = Field(description="HTTP-style error code, e.g. 404.")
    title: str = Field(description="Short error title.")
    description: List[str] = Field(default_factory=list, description="Human-readable error lines.")


class CaseFile(BaseModel):
    """The desk's mirror of a CutoverDesk migration-case handover."""

    case_reference: str = Field(description="Opaque case reference issued upstream by CutoverDesk.")
    hostname: str = Field(description="Registrable FQDN stored lowercase.")
    source_host: str = Field(description="The old shared host the site is leaving.")
    target_host: str = Field(description="The managed host the site moves to.")
    recorded_at: str = Field(description="UTC instant the handover was mirrored.")


class DocumentationPin(BaseModel):
    """A read-only mirror of the migration-guide version the plan rests on."""

    pin_reference: str = Field(description="Desk-issued reference such as DOCPIN-0001.")
    case_reference: str = Field(description="The case the pin belongs to.")
    version_number: int = Field(description="Numbered guide version pinned, e.g. 4.")
    source_url: str = Field(description="Documentation source URL copied from the catalogue.")
    published_at: str = Field(description="Guide version publication instant copied from the catalogue.")
    state_at_pin: Literal["current"] = Field(description="The version's catalogue state when pinned.")
    target_nameserver_pair: List[str] = Field(description="Two lowercase FQDNs, sorted.")
    serving_network: str = Field(description="CIDR the guide names as the host's serving network.")
    serving_network_holder: str = Field(description="Organization the guide names as holding that network.")
    ttl_seconds: int = Field(description="Delegation TTL the guide requires.")
    save_ahead_requirement: str = Field(description="The guide's save-ahead sentence, verbatim.")
    pinned_at: str = Field(description="UTC instant the pin was recorded.")


class DomainRead(BaseModel):
    """One observation of the public RDAP domain object for the case hostname."""

    read_reference: str = Field(description="Desk-issued reference such as DDR-2026-0001.")
    case_reference: str = Field(description="The case the read was filed against.")
    hostname: str = Field(description="Lowercase hostname read; equals the case hostname.")
    read_purpose: Literal["pre_change", "standing", "post_change"] = Field(
        description="Label for the observation; never adjudicates ordering."
    )
    rdap_source_url: Optional[str] = Field(default=None, description="RDAP self link, null when no service was found.")
    checked_as_of: str = Field(description="UTC instant the desk received the response.")
    read_outcome: Literal["found", "not_found", "error"] = Field(description="Outcome of the RDAP query.")
    rdap_error: Optional[RdapError] = Field(default=None, description="RFC 9083 error body when the read is not found.")
    registry_handle: Optional[str] = Field(default=None, description="Registry handle, e.g. 2138514_DOMAIN_COM-VRSN.")
    ldh_name: Optional[str] = Field(default=None, description="ldhName as returned by the registry, uppercase.")
    registrar_name: Optional[str] = Field(default=None, description="Registrar entity's vCard fn.")
    registrar_iana_id: Optional[str] = Field(default=None, description="Registrar's IANA Registrar ID.")
    created_at: Optional[str] = Field(default=None, description="registration event date.")
    expires_at: Optional[str] = Field(default=None, description="expiration event date.")
    last_changed_at: Optional[str] = Field(default=None, description="last changed event date.")
    registry_database_updated_at: Optional[str] = Field(default=None, description="last update of RDAP database event date.")
    status_codes: List[str] = Field(default_factory=list, description="RDAP/EPP status array as returned.")
    status_findings: List[str] = Field(default_factory=list, description="Derived findings from the status array.")
    delegation_nameservers: List[str] = Field(default_factory=list, description="Lowercase FQDN set of published nameservers.")
    delegation_signed: Optional[bool] = Field(default=None, description="secureDNS.delegationSigned when present.")
    rdap_conformance: List[str] = Field(default_factory=list, description="rdapConformance tokens as returned.")
    voided: bool = Field(default=False, description="True once void_read retired this observation.")
    voided_reason: Optional[Literal["wrong_hostname", "wrong_instant", "wrong_source", "issued_in_error"]] = Field(
        default=None, description="Why the observation was retired, else null."
    )

    @field_validator("status_codes")
    @classmethod
    def _known_status_codes(cls, values: List[str]) -> List[str]:
        for value in values:
            if value not in RDAP_STATUS_CODES:
                raise ValueError(f"unknown RDAP status code {value!r}; expected an RFC 5731 status code")
        return values

    @field_validator("status_findings")
    @classmethod
    def _known_findings(cls, values: List[str]) -> List[str]:
        for value in values:
            if value not in STATUS_FINDING_VALUES:
                raise ValueError(f"unknown status finding {value!r}")
        return values


class NetworkRead(BaseModel):
    """One observation of the public RDAP ip network object covering a queried address."""

    network_read_reference: str = Field(description="Desk-issued reference such as DNR-2026-0001.")
    case_reference: str = Field(description="The case the read was filed against.")
    documentation_pin_reference: str = Field(description="The active pin the read was judged against.")
    queried_address: str = Field(description="The IPv4 address actually queried.")
    documented_network: str = Field(description="CIDR copied from the pin at read time.")
    checked_as_of: str = Field(description="UTC instant the desk received the response.")
    read_outcome: Literal["found", "not_found", "error"] = Field(description="Outcome of the RDAP query.")
    rdap_error: Optional[RdapError] = Field(default=None, description="RFC 9083 error body when the read is not found.")
    rdap_source_url: Optional[str] = Field(default=None, description="RDAP self link for the queried address.")
    handle: Optional[str] = Field(default=None, description="Network handle.")
    start_address: Optional[str] = Field(default=None, description="startAddress of the returned block.")
    end_address: Optional[str] = Field(default=None, description="endAddress of the returned block.")
    ip_version: Optional[str] = Field(default=None, description="ipVersion, v4 or v6.")
    name: Optional[str] = Field(default=None, description="Network name as returned, not the organization.")
    type: Optional[str] = Field(default=None, description="Network type returned verbatim.")
    parent_handle: Optional[str] = Field(default=None, description="parentHandle of the returned block.")
    country: Optional[str] = Field(default=None, description="Country code of the block.")
    registered_organization: Optional[str] = Field(default=None, description="Registrant entity's vCard fn.")
    registered_address: Optional[str] = Field(default=None, description="Registrant's vCard adr label, verbatim.")
    registration_event_at: Optional[str] = Field(default=None, description="registration event date of the block.")
    last_changed_at: Optional[str] = Field(default=None, description="last changed event date of the block.")
    status_codes: List[str] = Field(default_factory=list, description="Network status array as returned.")
    covers_documented_network: bool = Field(description="True only when start/end span the whole documented CIDR.")
    registrant_matches_documentation: bool = Field(description="True when the registrant equals the pinned holder.")
    confirmation: Literal["match", "mismatch", "unavailable"] = Field(description="Judgement of the block against the pin.")
    voided: bool = Field(default=False, description="True once void_read retired this observation.")
    voided_reason: Optional[Literal["wrong_hostname", "wrong_instant", "wrong_source", "issued_in_error"]] = Field(
        default=None, description="Why the observation was retired, else null."
    )


class DocumentationRef(BaseModel):
    """The documentation block a domain check copies from its pin."""

    pin_reference: str = Field(description="The pin the check rests on.")
    version_number: int = Field(description="Pinned guide version number.")
    source_url: str = Field(description="Documentation source URL.")
    published_at: str = Field(description="Guide version publication instant.")
    state_at_pin: Literal["current"] = Field(description="The version's catalogue state when pinned.")


class DomainCheck(BaseModel):
    """The citable reference holding the pre-change and post-change delegation reads."""

    check_reference: str = Field(description="Desk-issued reference such as DDC-2026-0001.")
    case_reference: str = Field(description="The case the check belongs to.")
    hostname: str = Field(description="Lowercase hostname of the case.")
    documentation: DocumentationRef = Field(description="Documentation block copied from the pin at issue time.")
    documented_nameserver_pair: List[str] = Field(description="Two lowercase FQDNs, sorted, the verdict compares against.")
    documented_network: str = Field(description="CIDR copied from the pin.")
    network_read_reference: str = Field(description="The network read whose confirmation was match at issue time.")
    pre_change_read_reference: str = Field(description="The domain read designated as the pre-change standing.")
    post_change_read_reference: Optional[str] = Field(default=None, description="The latest non-void post-change read.")
    post_change_history: List[str] = Field(default_factory=list, description="Post-change reads in the order attached.")
    post_change_checked_as_of: Optional[str] = Field(default=None, description="checked_as_of of the current post-change read.")
    completeness: Literal["awaiting_post_change_read", "complete", "void"] = Field(description="Completeness of the check.")
    delegation_verdict: Literal["pending", "match", "mismatch"] = Field(description="Verdict against the documented pair.")
    citable: bool = Field(description="True only when complete, matching and not voided.")
    voided: bool = Field(description="True once the check or a read it depends on was voided.")
    voided_reason: Optional[
        Literal[
            "pre_change_read_voided",
            "network_read_voided",
            "wrong_hostname",
            "wrong_instant",
            "wrong_source",
            "issued_in_error",
        ]
    ] = Field(default=None, description="Why the check is void, else null.")
    issued_at: str = Field(description="UTC instant the check was issued.")


class MigrationGuideVersion(BaseModel):
    """One numbered version of Juniper Hosting's migration guide."""

    version_number: int = Field(description="Numbered guide version.")
    source_url: str = Field(description="Canonical URL of that version.")
    published_at: str = Field(description="Publication instant.")
    state: Literal["current", "withdrawn", "superseded"] = Field(description="Catalogue state.")
    state_reason: Optional[str] = Field(default=None, description="Why the version is not current, else null.")
    target_nameserver_pair: List[str] = Field(description="Two lowercase FQDNs the version names.")
    serving_network: str = Field(description="CIDR the version names as the serving network.")
    serving_network_holder: str = Field(description="Organization the version names as holding that network.")
    ttl_seconds: int = Field(description="Required delegation TTL.")
    save_ahead_requirement: str = Field(description="The version's save-ahead sentence, verbatim.")


class RegistryDomainRecord(BaseModel):
    """The simulated .com RDAP domain object held by the public registry."""

    handle: str = Field(description="Registry handle.")
    ldh_name: str = Field(description="ldhName as the registry returns it, uppercase.")
    registrar_name: str = Field(description="Registrar entity vCard fn.")
    registrar_iana_id: str = Field(description="IANA Registrar ID.")
    created_at: str = Field(description="registration event date.")
    expires_at: str = Field(description="expiration event date.")
    last_changed_before: str = Field(description="last changed event before the published delegation change.")
    last_changed_after: str = Field(description="last changed event once the documented pair is published.")
    database_updated_before: str = Field(description="RDAP database update event before the change.")
    database_updated_after: str = Field(description="RDAP database update event once the pair is published.")
    status_codes: List[str] = Field(default_factory=list, description="RDAP status array.")
    delegation_signed: bool = Field(default=False, description="secureDNS.delegationSigned.")
    rdap_conformance: List[str] = Field(default_factory=list, description="rdapConformance tokens.")
    rdap_base_url: str = Field(description="Base URL of the authoritative RDAP service.")


class NetworkBlock(BaseModel):
    """One IPv4 network object held by the simulated public registry."""

    handle: str = Field(description="Network handle.")
    cidr: str = Field(description="CIDR of the block.")
    start_address: str = Field(description="startAddress of the block.")
    end_address: str = Field(description="endAddress of the block.")
    name: str = Field(description="Network name.")
    type: str = Field(description="Network type, verbatim.")
    parent_handle: str = Field(description="parentHandle of the block.")
    country: str = Field(description="Country code.")
    registered_organization: str = Field(description="Registrant entity vCard fn.")
    registered_address: str = Field(description="Registrant vCard adr label, verbatim.")
    registration_event_at: str = Field(description="registration event date.")
    last_changed_at: str = Field(description="last changed event date.")
    status_codes: List[str] = Field(default_factory=list, description="Network status array.")
    ip_version: str = Field(description="ipVersion, v4 or v6.")
    rdap_base_url: str = Field(description="Base URL of the authoritative RDAP service.")


class RegistrySnapshot(BaseModel):
    """The simulated public registry this desk reads; no tool writes it."""

    hostname: str = Field(description="The one registered domain the simulator holds.")
    old_nameservers: List[str] = Field(description="Nameservers published before the declared publication instant.")
    documented_nameservers: List[str] = Field(description="Nameservers published at or after the publication instant.")
    publication_effective_at: str = Field(description="Instant the documented pair becomes publicly visible.")
    rdap_bootstrap_tlds: List[str] = Field(description="TLDs with an RDAP bootstrap entry in this simulator.")
    domain_record: RegistryDomainRecord = Field(description="The domain object held for the registered hostname.")
    network_blocks: List[NetworkBlock] = Field(description="IPv4 blocks the simulator can return.")


def _default_versions() -> Dict[str, MigrationGuideVersion]:
    versions = [
        MigrationGuideVersion(
            version_number=2,
            source_url="https://docs.juniperhost.net/migrate/v2",
            published_at="2025-04-15T00:00:00Z",
            state="superseded",
            state_reason="Superseded by version 4 on 2026-06-30.",
            target_nameserver_pair=["ns1.juniperhost.net", "ns2.juniperhost.net"],
            serving_network="203.0.113.0/24",
            serving_network_holder="Cascade Hosting Cooperative",
            ttl_seconds=7200,
            save_ahead_requirement="Save the delegation at least 7200 seconds (two TTLs) before verifying it.",
        ),
        MigrationGuideVersion(
            version_number=3,
            source_url="https://docs.juniperhost.net/migrate/v3",
            published_at="2025-11-12T00:00:00Z",
            state="withdrawn",
            state_reason="Withdrawn 2026-02-03 for stale TTL guidance.",
            target_nameserver_pair=["ns1.juniperhost.net", "ns2.juniperhost.net"],
            serving_network="203.0.113.0/24",
            serving_network_holder="Cascade Hosting Cooperative",
            ttl_seconds=300,
            save_ahead_requirement="Save the delegation at least 300 seconds before verifying it.",
        ),
        MigrationGuideVersion(
            version_number=4,
            source_url="https://docs.juniperhost.net/migrate",
            published_at="2026-06-30T00:00:00Z",
            state="current",
            state_reason=None,
            target_nameserver_pair=["ns1.juniperhost.net", "ns2.juniperhost.net"],
            serving_network="198.51.100.0/24",
            serving_network_holder="Juniper Hosting LLC",
            ttl_seconds=3600,
            save_ahead_requirement="Save the delegation at least 3600 seconds (one TTL) before verifying it.",
        ),
    ]
    return {str(version.version_number): version for version in versions}


def _default_registry() -> RegistrySnapshot:
    return RegistrySnapshot(
        hostname="copperkettlecoffee.com",
        old_nameservers=["ns1.oldhost.example", "ns2.oldhost.example"],
        documented_nameservers=["ns1.juniperhost.net", "ns2.juniperhost.net"],
        publication_effective_at="2026-07-20T21:00:00Z",
        rdap_bootstrap_tlds=["com", "net", "org"],
        domain_record=RegistryDomainRecord(
            handle="2138514_DOMAIN_COM-VRSN",
            ldh_name="COPPERKETTLECOFFEE.COM",
            registrar_name="Example Registrar, Inc.",
            registrar_iana_id="376",
            created_at="2019-03-14T00:00:00Z",
            expires_at="2027-03-14T00:00:00Z",
            last_changed_before="2025-02-11T18:22:07Z",
            last_changed_after="2026-07-20T21:00:00Z",
            database_updated_before="2026-07-20T15:58:41Z",
            database_updated_after="2026-07-20T21:00:00Z",
            status_codes=["client delete prohibited", "client transfer prohibited"],
            delegation_signed=False,
            rdap_conformance=["rdap_level_0", "icann_rdap_00", "icann_rdap_response_profile_0"],
            rdap_base_url="https://rdap.verisign.com/com/v1/",
        ),
        network_blocks=[
            NetworkBlock(
                handle="NET-198-51-100-0-1",
                cidr="198.51.100.0/24",
                start_address="198.51.100.0",
                end_address="198.51.100.255",
                name="JUNIPER-HOSTING",
                type="DIRECT ALLOCATION",
                parent_handle="NET-198-51-100-0-0",
                country="US",
                registered_organization="Juniper Hosting LLC",
                registered_address="1200 Cornwall Ave\nSuite 200\nBellingham, WA 98225\nUnited States",
                registration_event_at="2024-01-09T00:00:00Z",
                last_changed_at="2024-01-09T00:00:00Z",
                status_codes=["active"],
                ip_version="v4",
                rdap_base_url="https://rdap.arin.net/registry/",
            ),
            NetworkBlock(
                handle="NET-198-51-100-128-1",
                cidr="198.51.100.128/25",
                start_address="198.51.100.128",
                end_address="198.51.100.255",
                name="PUGET-MEDIA",
                type="REASSIGNMENT",
                parent_handle="NET-198-51-100-0-1",
                country="US",
                registered_organization="Puget Media Group",
                registered_address="2219 Rimland Dr\nBellingham, WA 98226\nUnited States",
                registration_event_at="2025-06-02T00:00:00Z",
                last_changed_at="2025-06-02T00:00:00Z",
                status_codes=["active"],
                ip_version="v4",
                rdap_base_url="https://rdap.arin.net/registry/",
            ),
            NetworkBlock(
                handle="NET-203-0-113-0-1",
                cidr="203.0.113.0/24",
                start_address="203.0.113.0",
                end_address="203.0.113.255",
                name="CASCADE-HOSTING",
                type="DIRECT ALLOCATION",
                parent_handle="NET-203-0-0-0-0",
                country="US",
                registered_organization="Cascade Hosting Cooperative",
                registered_address="714 Bay St\nOlympia, WA 98501\nUnited States",
                registration_event_at="2022-08-17T00:00:00Z",
                last_changed_at="2022-08-17T00:00:00Z",
                status_codes=["active"],
                ip_version="v4",
                rdap_base_url="https://rdap.arin.net/registry/",
            ),
        ],
    )


class MainModel(BaseModel):
    """The complete DomainDesk database."""

    current_time: str = Field(default="2026-07-20T16:00:00+00:00", description="The desk's current instant, UTC ISO-8601.")
    cases: Dict[str, CaseFile] = Field(default_factory=dict, description="Mirrored migration cases keyed by case_reference.")
    documentation_pins: Dict[str, DocumentationPin] = Field(default_factory=dict, description="Documentation pins keyed by pin_reference.")
    domain_reads: Dict[str, DomainRead] = Field(default_factory=dict, description="Domain registry observations keyed by read_reference.")
    network_reads: Dict[str, NetworkRead] = Field(default_factory=dict, description="Network registry observations keyed by network_read_reference.")
    domain_checks: Dict[str, DomainCheck] = Field(default_factory=dict, description="Domain checks keyed by check_reference.")
    documentation_versions: Dict[str, MigrationGuideVersion] = Field(
        default_factory=_default_versions, description="Fixed catalogue of guide versions keyed by version number."
    )
    registry: RegistrySnapshot = Field(default_factory=_default_registry, description="The simulated public registry this desk reads.")
    pin_seq: int = Field(default=0, description="Counter for pin references.")
    domain_read_seq: int = Field(default=0, description="Counter for domain read references.")
    network_read_seq: int = Field(default=0, description="Counter for network read references.")
    check_seq: int = Field(default=0, description="Counter for domain check references.")


DATABASE_SCHEMA = [
    RdapError,
    CaseFile,
    DocumentationPin,
    DomainRead,
    NetworkRead,
    DocumentationRef,
    DomainCheck,
    MigrationGuideVersion,
    RegistryDomainRecord,
    NetworkBlock,
    RegistrySnapshot,
    MainModel,
]


class DomainDesk:
    """The studio technical coordinator's read-only public-registry lookup desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _year(self) -> str:
        return _parse_instant(self.config.current_time).strftime("%Y")

    def _ref_taken(self, reference: str) -> bool:
        return (
            reference in self.config.domain_reads
            or reference in self.config.network_reads
            or reference in self.config.domain_checks
            or reference in self.config.documentation_pins
        )

    def _allocate(self, attribute: str, template: str) -> str:
        number = getattr(self.config, attribute)
        while True:
            number += 1
            reference = template.format(year=self._year(), number=number)
            if not self._ref_taken(reference):
                break
        setattr(self.config, attribute, number)
        return reference

    def _active_pin(self, case_reference: str) -> Optional[DocumentationPin]:
        active: Optional[DocumentationPin] = None
        for pin in self.config.documentation_pins.values():
            if pin.case_reference != case_reference:
                continue
            if active is None or _parse_instant(pin.pinned_at) >= _parse_instant(active.pinned_at):
                active = pin
        return active

    def _latest_network_read(self, case_reference: str) -> Optional[NetworkRead]:
        latest: Optional[NetworkRead] = None
        for read in self.config.network_reads.values():
            if read.case_reference != case_reference or read.voided:
                continue
            if latest is None or _parse_instant(read.checked_as_of) >= _parse_instant(latest.checked_as_of):
                latest = read
        return latest

    def _latest_found_read(self, case_reference: str, hostname: str) -> Optional[DomainRead]:
        latest: Optional[DomainRead] = None
        for read in self.config.domain_reads.values():
            if read.case_reference != case_reference or read.voided:
                continue
            if read.read_outcome != "found" or read.hostname != hostname:
                continue
            if latest is None or _parse_instant(read.checked_as_of) >= _parse_instant(latest.checked_as_of):
                latest = read
        return latest

    def _status_findings(self, codes: List[str]) -> List[str]:
        findings: List[str] = []
        if "client update prohibited" in codes or "server update prohibited" in codes:
            findings.append("update_prohibited")
        if "client hold" in codes or "server hold" in codes:
            findings.append("name_on_hold")
        if "pending delete" in codes or "redemption period" in codes:
            findings.append("deletion_path")
        if "inactive" in codes:
            findings.append("name_not_published")
        return findings

    def _read_wire(self, read: DomainRead) -> dict:
        payload = read.model_dump()
        payload["rdap_error"] = None if read.rdap_error is None else read.rdap_error.model_dump()
        return payload

    def _network_wire(self, read: NetworkRead) -> dict:
        payload = read.model_dump()
        payload["rdap_error"] = None if read.rdap_error is None else read.rdap_error.model_dump()
        return payload

    def _simulate_domain_read(self, hostname: str, purpose: str) -> dict:
        snapshot = self.config.registry
        record = snapshot.domain_record
        fields: Dict[str, object] = {
            "read_purpose": purpose,
            "rdap_source_url": None,
            "read_outcome": "error",
            "rdap_error": None,
            "registry_handle": None,
            "ldh_name": None,
            "registrar_name": None,
            "registrar_iana_id": None,
            "created_at": None,
            "expires_at": None,
            "last_changed_at": None,
            "registry_database_updated_at": None,
            "status_codes": [],
            "status_findings": [],
            "delegation_nameservers": [],
            "delegation_signed": None,
            "rdap_conformance": [],
        }
        tld = hostname.rsplit(".", 1)[-1]
        if tld not in snapshot.rdap_bootstrap_tlds:
            fields["rdap_error"] = RdapError(
                errorCode=502,
                title="RDAP Bootstrap Unavailable",
                description=[
                    f"No RDAP bootstrap service is known for the .{tld} TLD, so no authoritative public registry could be queried."
                ],
            )
            return fields
        if hostname != snapshot.hostname:
            fields["read_outcome"] = "not_found"
            fields["rdap_source_url"] = f"{record.rdap_base_url}domain/{hostname.upper()}"
            fields["rdap_error"] = RdapError(
                errorCode=404,
                title="Not Found",
                description=["The requested domain could not be found."],
            )
            return fields
        published = _parse_instant(self.config.current_time) >= _parse_instant(snapshot.publication_effective_at)
        fields.update(
            {
                "rdap_source_url": f"{record.rdap_base_url}domain/{record.ldh_name}",
                "read_outcome": "found",
                "rdap_error": None,
                "registry_handle": record.handle,
                "ldh_name": record.ldh_name,
                "registrar_name": record.registrar_name,
                "registrar_iana_id": record.registrar_iana_id,
                "created_at": record.created_at,
                "expires_at": record.expires_at,
                "last_changed_at": record.last_changed_after if published else record.last_changed_before,
                "registry_database_updated_at": record.database_updated_after if published else record.database_updated_before,
                "status_codes": list(record.status_codes),
                "status_findings": self._status_findings(record.status_codes),
                "delegation_nameservers": sorted(
                    name.lower() for name in (snapshot.documented_nameservers if published else snapshot.old_nameservers)
                ),
                "delegation_signed": record.delegation_signed,
                "rdap_conformance": list(record.rdap_conformance),
            }
        )
        return fields

    def _block_for(self, address: str) -> Optional[NetworkBlock]:
        parsed = ipaddress.ip_address(address)
        best: Optional[NetworkBlock] = None
        best_prefix = -1
        for block in self.config.registry.network_blocks:
            network = ipaddress.ip_network(block.cidr)
            if parsed not in network:
                continue
            if network.prefixlen > best_prefix:
                best = block
                best_prefix = network.prefixlen
        return best

    def _simulate_network_read(self, address: str) -> dict:
        block = self._block_for(address)
        if block is None:
            return {
                "read_outcome": "not_found",
                "rdap_error": RdapError(
                    errorCode=404,
                    title="Not Found",
                    description=["The requested network could not be found."],
                ),
                "rdap_source_url": f"https://rdap.arin.net/registry/ip/{address}",
                "handle": None,
                "start_address": None,
                "end_address": None,
                "ip_version": None,
                "name": None,
                "type": None,
                "parent_handle": None,
                "country": None,
                "registered_organization": None,
                "registered_address": None,
                "registration_event_at": None,
                "last_changed_at": None,
                "status_codes": [],
            }
        return {
            "read_outcome": "found",
            "rdap_error": None,
            "rdap_source_url": f"{block.rdap_base_url}ip/{address}",
            "handle": block.handle,
            "start_address": block.start_address,
            "end_address": block.end_address,
            "ip_version": block.ip_version,
            "name": block.name,
            "type": block.type,
            "parent_handle": block.parent_handle,
            "country": block.country,
            "registered_organization": block.registered_organization,
            "registered_address": block.registered_address,
            "registration_event_at": block.registration_event_at,
            "last_changed_at": block.last_changed_at,
            "status_codes": list(block.status_codes),
        }

    def _refresh_check(self, check: DomainCheck) -> None:
        if check.voided:
            check.citable = False
            return
        current: Optional[DomainRead] = None
        for reference in reversed(check.post_change_history):
            read = self.config.domain_reads.get(reference)
            if read is not None and not read.voided:
                current = read
                break
        check.post_change_read_reference = None if current is None else current.read_reference
        check.post_change_checked_as_of = None if current is None else current.checked_as_of
        if current is None:
            check.completeness = "awaiting_post_change_read"
            check.delegation_verdict = "pending"
        else:
            check.completeness = "complete"
            matches = current.read_outcome == "found" and set(current.delegation_nameservers) == set(
                check.documented_nameserver_pair
            )
            check.delegation_verdict = "match" if matches else "mismatch"
        check.citable = check.completeness == "complete" and check.delegation_verdict == "match" and not check.voided

    def _check_summary(self, check: DomainCheck) -> dict:
        return {
            "check_reference": check.check_reference,
            "completeness": check.completeness,
            "delegation_verdict": check.delegation_verdict,
            "post_change_read_reference": check.post_change_read_reference,
            "post_change_checked_as_of": check.post_change_checked_as_of,
            "citable": check.citable,
            "voided": check.voided,
        }

    # --- input helpers
    def _text(self, value, field):
        if not isinstance(value, str):
            return None, _refuse("invalid_argument", f"{field} must be a string.", field)
        return value, None

    def _key(self, value, field):
        if not isinstance(value, str):
            return None, _refuse("invalid_argument", f"{field} must be a string.", field)
        if value == "":
            return None, _refuse("invalid_argument", f"{field} must not be empty.", field)
        return value, None

    def _flag(self, value, field, default):
        if value is None:
            return default, None
        if not isinstance(value, bool):
            return None, _refuse("invalid_argument", f"{field} must be a boolean.", field)
        return value, None

    def _integer(self, value, field, minimum, maximum=None):
        if isinstance(value, bool) or not isinstance(value, int):
            return None, _refuse("invalid_argument", f"{field} must be an integer.", field)
        if value < minimum or (maximum is not None and value > maximum):
            bound = f"between {minimum} and {maximum}" if maximum is not None else f"of {minimum} or more"
            return None, _refuse("invalid_argument", f"{field} must be an integer {bound}.", field)
        return value, None

    def _paging(self, limit, offset):
        limit, error = self._integer(50 if limit is None else limit, "limit", 1, 100)
        if error is not None:
            return None, None, error
        offset, error = self._integer(0 if offset is None else offset, "offset", 0)
        if error is not None:
            return None, None, error
        return limit, offset, None

    def _case(self, case_reference):
        return self.config.cases.get(case_reference)

    def _store_domain_read(self, case_reference, hostname, purpose):
        fields = self._simulate_domain_read(hostname, purpose)
        read = DomainRead(
            read_reference="",
            case_reference=case_reference,
            hostname=hostname,
            checked_as_of=self._now(),
            **fields,
        )
        read.read_reference = self._allocate("domain_read_seq", "DDR-{year}-{number:04d}")
        self.config.domain_reads[read.read_reference] = read
        return read

    # --- tools
    @tool
    def open_case(
        self,
        case_reference: str,
        hostname: str,
        source_host: str,
        target_host: str,
    ) -> dict:
        """Mirror a CutoverDesk migration-case handover so every read, pin and check can be filed against it.

        Args:
            case_reference: Opaque case reference issued upstream by CutoverDesk, e.g. CKC-2026-07-20-01.
            hostname: Registrable public hostname of the client site, e.g. copperkettlecoffee.com; stored lowercase.
            source_host: The old shared host the site is leaving, as named in the handover.
            target_host: The managed host the site moves to, as named in the handover.

        Returns:
            {case: {case_reference, hostname, source_host, target_host, recorded_at}, created: bool}. A repeat
            handover with identical values returns the stored case with created=false.
        """
        for value, field in ((case_reference, "case_reference"), (hostname, "hostname")):
            _, error = self._key(value, field)
            if error is not None:
                return error
        for value, field in ((source_host, "source_host"), (target_host, "target_host")):
            _, error = self._text(value, field)
            if error is not None:
                return error
        lowered = hostname.lower()
        if not _valid_hostname(lowered):
            return _refuse(
                "invalid_hostname",
                f"hostname {hostname!r} is not a bare registrable FQDN; supply a name such as copperkettlecoffee.com "
                "with no scheme, path or trailing dot.",
                "hostname",
            )
        existing = self.config.cases.get(case_reference)
        if existing is not None:
            if (
                existing.hostname == lowered
                and existing.source_host == source_host
                and existing.target_host == target_host
            ):
                return {"case": existing.model_dump(), "created": False}
            return _refuse(
                "case_reference_conflict",
                f"Case {case_reference} is already mirrored for hostname {existing.hostname} "
                f"({existing.source_host} to {existing.target_host}); a case reference cannot be re-bound.",
                "case_reference",
            )
        for other in self.config.cases.values():
            if other.hostname == lowered:
                return _refuse(
                    "hostname_already_cased",
                    f"Hostname {lowered} is already mirrored under case {other.case_reference}.",
                    "hostname",
                )
        case = CaseFile(
            case_reference=case_reference,
            hostname=lowered,
            source_host=source_host,
            target_host=target_host,
            recorded_at=self._now(),
        )
        self.config.cases[case_reference] = case
        return {"case": case.model_dump(), "created": True}

    @tool
    def get_case(self, case_reference: str) -> dict:
        """Read back a mirrored case with the reference-level state of its pin, reads and checks.

        Args:
            case_reference: The mirrored case reference returned by open_case.

        Returns:
            {case, active_pin, domain_reads, network_reads, domain_checks}: the case file, its active pin summary
            (or null) and the reference rows filed against it, oldest first. Pure read; no registry is queried.
        """
        _, error = self._key(case_reference, "case_reference")
        if error is not None:
            return error
        case = self._case(case_reference)
        if case is None:
            return _refuse("case_not_found", f"No mirrored case {case_reference}.", "case_reference")
        pin = self._active_pin(case_reference)
        reads = sorted(
            (read for read in self.config.domain_reads.values() if read.case_reference == case_reference),
            key=lambda read: (_parse_instant(read.checked_as_of), read.read_reference),
        )
        network_reads = sorted(
            (read for read in self.config.network_reads.values() if read.case_reference == case_reference),
            key=lambda read: (_parse_instant(read.checked_as_of), read.network_read_reference),
        )
        checks = sorted(
            (check for check in self.config.domain_checks.values() if check.case_reference == case_reference),
            key=lambda check: (_parse_instant(check.issued_at), check.check_reference),
        )
        return {
            "case": case.model_dump(),
            "active_pin": None
            if pin is None
            else {
                "pin_reference": pin.pin_reference,
                "version_number": pin.version_number,
                "state_at_pin": pin.state_at_pin,
                "pinned_at": pin.pinned_at,
            },
            "domain_reads": [
                {
                    "read_reference": read.read_reference,
                    "read_purpose": read.read_purpose,
                    "checked_as_of": read.checked_as_of,
                    "read_outcome": read.read_outcome,
                    "delegation_nameservers": list(read.delegation_nameservers),
                    "voided": read.voided,
                }
                for read in reads
            ],
            "network_reads": [
                {
                    "network_read_reference": read.network_read_reference,
                    "confirmation": read.confirmation,
                    "voided": read.voided,
                }
                for read in network_reads
            ],
            "domain_checks": [
                {
                    "check_reference": check.check_reference,
                    "completeness": check.completeness,
                    "delegation_verdict": check.delegation_verdict,
                    "citable": check.citable,
                }
                for check in checks
            ],
        }

    @tool
    def list_cases(
        self,
        hostname: Optional[str] = None,
        citable_check: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List mirrored migration cases newest first, optionally filtered by hostname or citable-check state.

        Args:
            hostname: Optional exact hostname filter, compared lowercase, e.g. copperkettlecoffee.com.
            citable_check: True returns only cases holding at least one citable domain check; False only cases with none.
            limit: Maximum rows to return, 1-100; default 50.
            offset: Rows to skip for paging; default 0.

        Returns:
            {cases: [{case_reference, hostname, source_host, target_host, recorded_at, domain_read_count,
            domain_check_count, has_citable_check}], total, limit, offset}. Pure read.
        """
        wanted, error = (None, None) if hostname is None else self._key(hostname, "hostname")
        if error is not None:
            return error
        flag, error = self._flag(citable_check, "citable_check", None)
        if error is not None:
            return error
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        rows = []
        for case in self.config.cases.values():
            if wanted is not None and case.hostname != wanted.lower():
                continue
            checks = [c for c in self.config.domain_checks.values() if c.case_reference == case.case_reference]
            has_citable = any(c.citable for c in checks)
            if flag is not None and has_citable != flag:
                continue
            rows.append(
                {
                    "case_reference": case.case_reference,
                    "hostname": case.hostname,
                    "source_host": case.source_host,
                    "target_host": case.target_host,
                    "recorded_at": case.recorded_at,
                    "domain_read_count": sum(
                        1 for r in self.config.domain_reads.values() if r.case_reference == case.case_reference
                    ),
                    "domain_check_count": len(checks),
                    "has_citable_check": has_citable,
                }
            )
        rows.sort(key=lambda row: (_parse_instant(row["recorded_at"]), row["case_reference"]), reverse=True)
        return {"cases": rows[offset : offset + limit], "total": len(rows), "limit": limit, "offset": offset}

    @tool
    def list_documentation_versions(self, state: Optional[str] = None) -> dict:
        """List Juniper Hosting's numbered migration-guide versions with their state and requirement lines.

        Args:
            state: Optional filter; one of current, withdrawn, superseded.

        Returns:
            {versions: [{version_number, source_url, published_at, state, state_reason, target_nameserver_pair,
            serving_network, serving_network_holder, ttl_seconds, save_ahead_requirement}], total}, ordered by
            version_number. Pure read over fixed reference data.
        """
        if state is not None:
            if not isinstance(state, str):
                return _refuse("invalid_argument", "state must be a string.", "state")
            if state not in GUIDE_STATES:
                return _refuse(
                    "invalid_state",
                    f"state {state!r} is not a guide-version state; use one of {', '.join(GUIDE_STATES)}.",
                    "state",
                )
        versions = sorted(self.config.documentation_versions.values(), key=lambda v: v.version_number)
        rows = [v.model_dump() for v in versions if state is None or v.state == state]
        return {"versions": rows, "total": len(rows)}

    @tool
    def pin_documentation_version(self, case_reference: str, version_number: int, source_url: str) -> dict:
        """Record the current migration-guide version the plan rests on, with its source URL and publication date.

        Args:
            case_reference: Mirrored case reference from open_case.
            version_number: Numbered guide version being pinned, e.g. 4; it must be current in the catalogue.
            source_url: Source URL of that version as read from list_documentation_versions; must match exactly.

        Returns:
            {pin: {pin_reference, case_reference, version_number, source_url, published_at, state_at_pin,
            target_nameserver_pair, serving_network, serving_network_holder, ttl_seconds, save_ahead_requirement,
            pinned_at}, created}. Re-pinning the active version returns that pin with created=false.
        """
        _, error = self._key(case_reference, "case_reference")
        if error is not None:
            return error
        _, error = self._text(source_url, "source_url")
        if error is not None:
            return error
        version_number, error = self._integer(version_number, "version_number", 1)
        if error is not None:
            return error
        if self._case(case_reference) is None:
            return _refuse("case_not_found", f"No mirrored case {case_reference}.", "case_reference")
        version = self.config.documentation_versions.get(str(version_number))
        if version is None:
            return _refuse(
                "version_not_found",
                f"Migration guide version {version_number} is not in the catalogue; "
                f"known versions are {', '.join(sorted(self.config.documentation_versions, key=int))}.",
                "version_number",
            )
        if version.source_url != source_url:
            return _refuse(
                "source_url_mismatch",
                f"Version {version_number} is published at {version.source_url}, not {source_url!r}.",
                "source_url",
            )
        if version.state != "current":
            current = [v for v in self.config.documentation_versions.values() if v.state == "current"]
            hint = f"pin version {current[0].version_number}, which is current" if current else "no version is current"
            return _refuse(
                "version_not_current",
                f"Migration guide version {version_number} is {version.state} "
                f"({version.state_reason}); {hint}.",
                "version_number",
            )
        active = self._active_pin(case_reference)
        if active is not None and active.version_number == version.version_number:
            return {"pin": active.model_dump(), "created": False}
        pin = DocumentationPin(
            pin_reference="",
            case_reference=case_reference,
            version_number=version.version_number,
            source_url=version.source_url,
            published_at=version.published_at,
            state_at_pin="current",
            target_nameserver_pair=sorted(name.lower() for name in version.target_nameserver_pair),
            serving_network=version.serving_network,
            serving_network_holder=version.serving_network_holder,
            ttl_seconds=version.ttl_seconds,
            save_ahead_requirement=version.save_ahead_requirement,
            pinned_at=self._now(),
        )
        pin.pin_reference = self._allocate("pin_seq", "DOCPIN-{number:04d}")
        self.config.documentation_pins[pin.pin_reference] = pin
        return {"pin": pin.model_dump(), "created": True}

    @tool
    def record_domain_read(self, case_reference: str, hostname: str, read_purpose: str) -> dict:
        """Perform and record a read-only public RDAP domain read for the case hostname as of now.

        Args:
            case_reference: Mirrored case reference from open_case.
            hostname: Hostname to read, e.g. copperkettlecoffee.com; must equal the case hostname lowercased.
            read_purpose: pre_change for the standing taken before the cutover is saved, standing for any other
                observation; the label never adjudicates ordering.

        Returns:
            {read: {read_reference, case_reference, hostname, read_purpose, rdap_source_url, checked_as_of,
            read_outcome, rdap_error, registry_handle, ldh_name, registrar_name, registrar_iana_id, created_at,
            expires_at, last_changed_at, registry_database_updated_at, status_codes, status_findings,
            delegation_nameservers, delegation_signed, rdap_conformance, voided, voided_reason}}. A 404 or a failed
            query is recorded with read_outcome, not refused; nothing is written to any registry.
        """
        for value, field in ((case_reference, "case_reference"), (hostname, "hostname")):
            _, error = self._key(value, field)
            if error is not None:
                return error
        _, error = self._text(read_purpose, "read_purpose")
        if error is not None:
            return error
        if read_purpose not in ("pre_change", "standing"):
            return _refuse(
                "invalid_purpose",
                f"read_purpose {read_purpose!r} is not accepted here; use pre_change for the standing taken before "
                "the cutover is saved or standing for any other observation.",
                "read_purpose",
            )
        case = self._case(case_reference)
        if case is None:
            return _refuse("case_not_found", f"No mirrored case {case_reference}.", "case_reference")
        lowered = hostname.lower()
        if lowered != case.hostname:
            return _refuse(
                "hostname_mismatch",
                f"Case {case_reference} is mirrored for hostname {case.hostname}; {hostname!r} cannot be read against it.",
                "hostname",
            )
        read = self._store_domain_read(case_reference, lowered, read_purpose)
        return {"read": self._read_wire(read)}

    @tool
    def record_network_read(self, case_reference: str, address: str) -> dict:
        """Read the public RDAP network object covering an address inside the pinned serving network.

        Args:
            case_reference: Mirrored case reference from open_case.
            address: IPv4 address inside the pinned serving network to query, e.g. 198.51.100.10.

        Returns:
            {network_read: {network_read_reference, case_reference, documentation_pin_reference, queried_address,
            documented_network, checked_as_of, read_outcome, rdap_error, rdap_source_url, handle, start_address,
            end_address, ip_version, name, type, parent_handle, country, registered_organization,
            registered_address, registration_event_at, last_changed_at, status_codes, covers_documented_network,
            registrant_matches_documentation, confirmation, voided, voided_reason}}. A block that fails a judgement
            is stored with confirmation=mismatch rather than refused.
        """
        _, error = self._key(case_reference, "case_reference")
        if error is not None:
            return error
        _, error = self._text(address, "address")
        if error is not None:
            return error
        if self._case(case_reference) is None:
            return _refuse("case_not_found", f"No mirrored case {case_reference}.", "case_reference")
        pin = self._active_pin(case_reference)
        if pin is None:
            return _refuse(
                "no_active_pin",
                f"Case {case_reference} has no documentation pin; pin the migration-guide version first so the "
                "serving network and holder are known.",
                "case_reference",
            )
        try:
            parsed = ipaddress.IPv4Address(address.strip())
        except ValueError:
            return _refuse(
                "invalid_address",
                f"address {address!r} is not a dotted-quad IPv4 address such as 198.51.100.10.",
                "address",
            )
        documented = ipaddress.ip_network(pin.serving_network)
        if parsed not in documented:
            return _refuse(
                "address_outside_documented_network",
                f"address {address} is outside the pinned serving network {pin.serving_network}; query an address "
                "inside that network.",
                "address",
            )
        fields = self._simulate_network_read(str(parsed))
        covers = False
        if fields["read_outcome"] == "found":
            start = ipaddress.ip_address(fields["start_address"])
            end = ipaddress.ip_address(fields["end_address"])
            covers = (
                start.version == documented.version
                and documented.network_address >= start
                and documented.broadcast_address <= end
            )
        organization = fields["registered_organization"]
        registrant_matches = (
            fields["read_outcome"] == "found"
            and organization is not None
            and organization.strip().lower() == pin.serving_network_holder.strip().lower()
        )
        if fields["read_outcome"] != "found":
            confirmation = "unavailable"
        elif covers and registrant_matches:
            confirmation = "match"
        else:
            confirmation = "mismatch"
        read = NetworkRead(
            network_read_reference="",
            case_reference=case_reference,
            documentation_pin_reference=pin.pin_reference,
            queried_address=str(parsed),
            documented_network=pin.serving_network,
            checked_as_of=self._now(),
            covers_documented_network=covers,
            registrant_matches_documentation=registrant_matches,
            confirmation=confirmation,
            **fields,
        )
        read.network_read_reference = self._allocate("network_read_seq", "DNR-{year}-{number:04d}")
        self.config.network_reads[read.network_read_reference] = read
        return {"network_read": self._network_wire(read)}

    @tool
    def issue_domain_check(
        self,
        case_reference: str,
        network_read_reference: Optional[str] = None,
        pre_change_read_reference: Optional[str] = None,
    ) -> dict:
        """Issue the case's citable domain check reference before the change is saved.

        Args:
            case_reference: Mirrored case reference from open_case.
            network_read_reference: Network read to bind, from record_network_read; omit to bind the latest
                non-void matching read for the case.
            pre_change_read_reference: Domain read to designate as the pre-change standing, from
                record_domain_read; omit to use the latest non-void found read for the case hostname.

        Returns:
            {check: {check_reference, case_reference, hostname, documentation, documented_nameserver_pair,
            documented_network, network_read_reference, pre_change_read_reference, post_change_read_reference,
            post_change_history, post_change_checked_as_of, completeness, delegation_verdict, citable, voided,
            voided_reason, issued_at}}. The check starts awaiting the post-change read; no registry is queried.
        """
        for value, field in (
            (case_reference, "case_reference"),
            (network_read_reference, "network_read_reference"),
            (pre_change_read_reference, "pre_change_read_reference"),
        ):
            if value is None:
                continue
            _, error = self._key(value, field)
            if error is not None:
                return error
        case = self._case(case_reference)
        if case is None:
            return _refuse("case_not_found", f"No mirrored case {case_reference}.", "case_reference")
        pin = self._active_pin(case_reference)
        if pin is None:
            return _refuse(
                "no_documentation_pin",
                f"Case {case_reference} has no documentation pin; pin the current migration-guide version first.",
                "case_reference",
            )
        version = self.config.documentation_versions.get(str(pin.version_number))
        if version is None or version.state != "current":
            return _refuse(
                "documentation_version_not_current",
                f"Pinned guide version {pin.version_number} is no longer current in the catalogue; re-pin a current "
                "version before issuing a check.",
                "case_reference",
            )
        if network_read_reference is None:
            chosen_network = self._latest_network_read(case_reference)
            if chosen_network is None:
                return _refuse(
                    "network_read_unusable",
                    f"Case {case_reference} has no live network read; record one for an address inside "
                    f"{pin.serving_network}.",
                    "network_read_reference",
                )
        else:
            chosen_network = self.config.network_reads.get(network_read_reference)
            if chosen_network is None or chosen_network.case_reference != case_reference:
                return _refuse(
                    "unknown_read_reference",
                    f"No network read {network_read_reference} is filed against case {case_reference}.",
                    "network_read_reference",
                )
        if (
            chosen_network.voided
            or chosen_network.confirmation != "match"
            or chosen_network.documented_network != pin.serving_network
        ):
            return _refuse(
                "network_read_unusable",
                f"Network read {chosen_network.network_read_reference} has confirmation "
                f"{chosen_network.confirmation} for {chosen_network.documented_network}; a check needs a network read "
                f"spanning {pin.serving_network} registered to {pin.serving_network_holder}.",
                "network_read_reference",
            )
        if pre_change_read_reference is None:
            chosen_read = self._latest_found_read(case_reference, case.hostname)
            if chosen_read is None:
                return _refuse(
                    "pre_change_read_unusable",
                    f"Case {case_reference} has no live found domain read for {case.hostname}; record the pre-change "
                    "read first.",
                    "pre_change_read_reference",
                )
        else:
            chosen_read = self.config.domain_reads.get(pre_change_read_reference)
            if chosen_read is None or chosen_read.case_reference != case_reference:
                return _refuse(
                    "unknown_read_reference",
                    f"No domain read {pre_change_read_reference} is filed against case {case_reference}.",
                    "pre_change_read_reference",
                )
        if chosen_read.voided or chosen_read.read_outcome != "found" or chosen_read.hostname != case.hostname:
            return _refuse(
                "pre_change_read_unusable",
                f"Domain read {chosen_read.read_reference} is not a live found read of {case.hostname} "
                f"(outcome {chosen_read.read_outcome}, voided={chosen_read.voided}); record a fresh pre-change read.",
                "pre_change_read_reference",
            )
        check = DomainCheck(
            check_reference="",
            case_reference=case_reference,
            hostname=case.hostname,
            documentation=DocumentationRef(
                pin_reference=pin.pin_reference,
                version_number=pin.version_number,
                source_url=pin.source_url,
                published_at=pin.published_at,
                state_at_pin=pin.state_at_pin,
            ),
            documented_nameserver_pair=sorted(name.lower() for name in pin.target_nameserver_pair),
            documented_network=pin.serving_network,
            network_read_reference=chosen_network.network_read_reference,
            pre_change_read_reference=chosen_read.read_reference,
            post_change_read_reference=None,
            post_change_history=[],
            post_change_checked_as_of=None,
            completeness="awaiting_post_change_read",
            delegation_verdict="pending",
            citable=False,
            voided=False,
            voided_reason=None,
            issued_at=self._now(),
        )
        check.check_reference = self._allocate("check_seq", "DDC-{year}-{number:04d}")
        self.config.domain_checks[check.check_reference] = check
        return {"check": check.model_dump()}

    @tool
    def record_post_change_read(self, check_reference: str) -> dict:
        """Read the public delegation again and attach that observation to the case's check reference.

        Args:
            check_reference: Domain check reference from issue_domain_check.

        Returns:
            {check: {check_reference, case_reference, hostname, documentation, documented_nameserver_pair,
            documented_network, network_read_reference, pre_change_read_reference, post_change_read_reference,
            post_change_history, post_change_checked_as_of, completeness, delegation_verdict, citable, voided,
            voided_reason, issued_at}, post_change_read: {read_reference, read_purpose, checked_as_of, read_outcome,
            delegation_nameservers, last_changed_at, status_findings, voided}}. A mismatch is recorded, not refused.
        """
        _, error = self._key(check_reference, "check_reference")
        if error is not None:
            return error
        check = self.config.domain_checks.get(check_reference)
        if check is None:
            return _refuse("check_not_found", f"No domain check {check_reference}.", "check_reference")
        if check.voided:
            return _refuse(
                "check_void",
                f"Domain check {check_reference} is voided ({check.voided_reason}); issue a new check before reading "
                "the post-change delegation.",
                "check_reference",
            )
        read = self._store_domain_read(check.case_reference, check.hostname, "post_change")
        check.post_change_history.append(read.read_reference)
        self._refresh_check(check)
        return {
            "check": check.model_dump(),
            "post_change_read": {
                "read_reference": read.read_reference,
                "read_purpose": read.read_purpose,
                "checked_as_of": read.checked_as_of,
                "read_outcome": read.read_outcome,
                "delegation_nameservers": list(read.delegation_nameservers),
                "last_changed_at": read.last_changed_at,
                "status_findings": list(read.status_findings),
                "voided": read.voided,
            },
        }

    @tool
    def get_domain_check(self, check_reference: str) -> dict:
        """Read a check reference back with both delegation reads side by side and the verdict.

        Args:
            check_reference: Domain check reference from issue_domain_check or list_domain_checks.

        Returns:
            {check: {...}, pre_change_read, post_change_read, network_read}: the check with its documentation block,
            documented pair and network, completeness, delegation verdict, citable, voided and both checked-as-of
            instants, plus the embedded reads (null when absent). Pure read; no registry is re-queried.
        """
        _, error = self._key(check_reference, "check_reference")
        if error is not None:
            return error
        check = self.config.domain_checks.get(check_reference)
        if check is None:
            return _refuse("check_not_found", f"No domain check {check_reference}.", "check_reference")
        pre = self.config.domain_reads.get(check.pre_change_read_reference)
        post = (
            None
            if check.post_change_read_reference is None
            else self.config.domain_reads.get(check.post_change_read_reference)
        )
        network = self.config.network_reads.get(check.network_read_reference)
        return {
            "check": check.model_dump(),
            "pre_change_read": None if pre is None else self._read_wire(pre),
            "post_change_read": None if post is None else self._read_wire(post),
            "network_read": None if network is None else self._network_wire(network),
        }

    @tool
    def get_documentation_pin(self, pin_reference: str) -> dict:
        """Read a documentation pin back with its source URL, publication date and requirement lines.

        Args:
            pin_reference: Pin reference from pin_documentation_version, get_case or get_domain_check.

        Returns:
            {pin: {pin_reference, case_reference, version_number, source_url, published_at, state_at_pin,
            target_nameserver_pair, serving_network, serving_network_holder, ttl_seconds, save_ahead_requirement,
            pinned_at}, is_active}: is_active is true when it is the case's most recently pinned record.
        """
        _, error = self._key(pin_reference, "pin_reference")
        if error is not None:
            return error
        pin = self.config.documentation_pins.get(pin_reference)
        if pin is None:
            return _refuse("pin_not_found", f"No documentation pin {pin_reference}.", "pin_reference")
        active = self._active_pin(pin.case_reference)
        return {"pin": pin.model_dump(), "is_active": active is not None and active.pin_reference == pin.pin_reference}

    @tool
    def list_domain_reads(
        self,
        case_reference: str,
        include_voided: Optional[bool] = None,
        read_purpose: Optional[str] = None,
        read_outcome: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the domain reads filed for a case, newest checked-as-of first, including voided ones.

        Args:
            case_reference: Mirrored case reference from open_case.
            include_voided: Include reads retired by void_read; default true.
            read_purpose: Optional filter; one of pre_change, standing, post_change.
            read_outcome: Optional filter; one of found, not_found, error.
            limit: Maximum rows to return, 1-100; default 50.
            offset: Rows to skip for paging; default 0.

        Returns:
            {reads: [full domain read objects], total, limit, offset}. Pure read over recorded observations.
        """
        _, error = self._key(case_reference, "case_reference")
        if error is not None:
            return error
        flag, error = self._flag(include_voided, "include_voided", True)
        if error is not None:
            return error
        if read_purpose is not None:
            if not isinstance(read_purpose, str):
                return _refuse("invalid_argument", "read_purpose must be a string.", "read_purpose")
            if read_purpose not in READ_PURPOSES:
                return _refuse(
                    "invalid_purpose",
                    f"read_purpose {read_purpose!r} is not one of {', '.join(READ_PURPOSES)}.",
                    "read_purpose",
                )
        if read_outcome is not None:
            if not isinstance(read_outcome, str):
                return _refuse("invalid_argument", "read_outcome must be a string.", "read_outcome")
            if read_outcome not in READ_OUTCOMES:
                return _refuse(
                    "invalid_outcome",
                    f"read_outcome {read_outcome!r} is not one of {', '.join(READ_OUTCOMES)}.",
                    "read_outcome",
                )
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        if self._case(case_reference) is None:
            return _refuse("case_not_found", f"No mirrored case {case_reference}.", "case_reference")
        rows = []
        for read in self.config.domain_reads.values():
            if read.case_reference != case_reference:
                continue
            if not flag and read.voided:
                continue
            if read_purpose is not None and read.read_purpose != read_purpose:
                continue
            if read_outcome is not None and read.read_outcome != read_outcome:
                continue
            rows.append(self._read_wire(read))
        rows.sort(key=lambda row: (_parse_instant(row["checked_as_of"]), row["read_reference"]), reverse=True)
        return {"reads": rows[offset : offset + limit], "total": len(rows), "limit": limit, "offset": offset}

    @tool
    def list_network_reads(
        self,
        case_reference: str,
        confirmation: Optional[str] = None,
        include_voided: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the network reads filed for a case with their confirmation outcome, newest first.

        Args:
            case_reference: Mirrored case reference from open_case.
            confirmation: Optional filter; one of match, mismatch, unavailable.
            include_voided: Include reads retired by void_read; default true.
            limit: Maximum rows to return, 1-100; default 50.
            offset: Rows to skip for paging; default 0.

        Returns:
            {network_reads: [full network read objects], total, limit, offset}. Pure read over recorded observations.
        """
        _, error = self._key(case_reference, "case_reference")
        if error is not None:
            return error
        if confirmation is not None:
            if not isinstance(confirmation, str):
                return _refuse("invalid_argument", "confirmation must be a string.", "confirmation")
            if confirmation not in CONFIRMATIONS:
                return _refuse(
                    "invalid_confirmation",
                    f"confirmation {confirmation!r} is not one of {', '.join(CONFIRMATIONS)}.",
                    "confirmation",
                )
        flag, error = self._flag(include_voided, "include_voided", True)
        if error is not None:
            return error
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        if self._case(case_reference) is None:
            return _refuse("case_not_found", f"No mirrored case {case_reference}.", "case_reference")
        rows = []
        for read in self.config.network_reads.values():
            if read.case_reference != case_reference:
                continue
            if not flag and read.voided:
                continue
            if confirmation is not None and read.confirmation != confirmation:
                continue
            rows.append(self._network_wire(read))
        rows.sort(
            key=lambda row: (_parse_instant(row["checked_as_of"]), row["network_read_reference"]), reverse=True
        )
        return {"network_reads": rows[offset : offset + limit], "total": len(rows), "limit": limit, "offset": offset}

    @tool
    def list_domain_checks(
        self,
        case_reference: str,
        citable_only: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the domain checks issued for a case, newest issued first, with their citable state.

        Args:
            case_reference: Mirrored case reference from open_case.
            citable_only: When true return only checks with citable=true; default false returns all checks.
            limit: Maximum rows to return, 1-100; default 50.
            offset: Rows to skip for paging; default 0.

        Returns:
            {checks: [{check_reference, case_reference, hostname, documentation_version,
            documentation_pin_reference, documented_nameserver_pair, documented_network, pre_change_read_reference,
            post_change_read_reference, post_change_checked_as_of, completeness, delegation_verdict, citable, voided,
            issued_at}], total, limit, offset}. Pure read.
        """
        _, error = self._key(case_reference, "case_reference")
        if error is not None:
            return error
        flag, error = self._flag(citable_only, "citable_only", False)
        if error is not None:
            return error
        limit, offset, error = self._paging(limit, offset)
        if error is not None:
            return error
        if self._case(case_reference) is None:
            return _refuse("case_not_found", f"No mirrored case {case_reference}.", "case_reference")
        rows = []
        for check in self.config.domain_checks.values():
            if check.case_reference != case_reference:
                continue
            if flag and not check.citable:
                continue
            rows.append(
                {
                    "check_reference": check.check_reference,
                    "case_reference": check.case_reference,
                    "hostname": check.hostname,
                    "documentation_version": check.documentation.version_number,
                    "documentation_pin_reference": check.documentation.pin_reference,
                    "documented_nameserver_pair": list(check.documented_nameserver_pair),
                    "documented_network": check.documented_network,
                    "pre_change_read_reference": check.pre_change_read_reference,
                    "post_change_read_reference": check.post_change_read_reference,
                    "post_change_checked_as_of": check.post_change_checked_as_of,
                    "completeness": check.completeness,
                    "delegation_verdict": check.delegation_verdict,
                    "citable": check.citable,
                    "voided": check.voided,
                    "issued_at": check.issued_at,
                }
            )
        rows.sort(key=lambda row: (_parse_instant(row["issued_at"]), row["check_reference"]), reverse=True)
        return {"checks": rows[offset : offset + limit], "total": len(rows), "limit": limit, "offset": offset}

    @tool
    def void_read(self, reference: str, reason: str) -> dict:
        """Retire a mistaken observation or check without editing it, so a fresh record can take its place.

        Args:
            reference: read_reference, network_read_reference or check_reference to retire; resolved across the
                three record kinds.
            reason: One of wrong_hostname, wrong_instant, wrong_source, issued_in_error.

        Returns:
            {voided: {record_type, reference, voided, voided_reason}, affected_checks: [{check_reference,
            completeness, delegation_verdict, post_change_read_reference, post_change_checked_as_of, citable,
            voided}]}. The record and its observed values stay readable; nothing is deleted or rewritten.
        """
        _, error = self._key(reference, "reference")
        if error is not None:
            return error
        _, error = self._text(reason, "reason")
        if error is not None:
            return error
        if reason not in VOID_REASONS:
            return _refuse(
                "invalid_reason",
                f"reason {reason!r} is not accepted; use one of {', '.join(VOID_REASONS)}.",
                "reason",
            )
        read = self.config.domain_reads.get(reference)
        network = self.config.network_reads.get(reference)
        check = self.config.domain_checks.get(reference)
        if read is None and network is None and check is None:
            return _refuse("reference_not_found", f"No read or check {reference}.", "reference")
        target = read if read is not None else (network if network is not None else check)
        if target.voided:
            return _refuse(
                "already_void",
                f"Record {reference} is already voided ({target.voided_reason}).",
                "reference",
            )
        record_type = "domain_read" if read is not None else ("network_read" if network is not None else "domain_check")
        affected: List[DomainCheck] = []
        if read is not None:
            read.voided = True
            read.voided_reason = reason
            for candidate in self.config.domain_checks.values():
                if candidate.pre_change_read_reference == read.read_reference:
                    candidate.voided = True
                    candidate.voided_reason = "pre_change_read_voided"
                    candidate.completeness = "void"
                    candidate.citable = False
                    affected.append(candidate)
                elif read.read_reference in candidate.post_change_history:
                    self._refresh_check(candidate)
                    affected.append(candidate)
        elif network is not None:
            network.voided = True
            network.voided_reason = reason
            for candidate in self.config.domain_checks.values():
                if candidate.network_read_reference == network.network_read_reference:
                    candidate.voided = True
                    candidate.voided_reason = "network_read_voided"
                    candidate.completeness = "void"
                    candidate.citable = False
                    affected.append(candidate)
        else:
            check.voided = True
            check.voided_reason = reason
            check.citable = False
            affected.append(check)
        return {
            "voided": {
                "record_type": record_type,
                "reference": reference,
                "voided": True,
                "voided_reason": target.voided_reason,
            },
            "affected_checks": [self._check_summary(item) for item in affected],
        }


TOOL_CLASS = DomainDesk


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate DomainDesk domain invariants for a Seed or Advance write."""
    try:
        state = MainModel(**after)
    except Exception as exc:  # noqa: BLE001 - surfaced as an authoring refusal
        raise ValueError(f"state does not load as a DomainDesk database: {exc}") from exc
    for reference, read in state.domain_reads.items():
        case = state.cases.get(read.case_reference)
        if case is None:
            raise ValueError(
                f"domain read {reference}: case_reference {read.case_reference!r} must name a mirrored case."
            )
        if read.hostname != case.hostname:
            raise ValueError(
                f"domain read {reference}: hostname {read.hostname!r} must equal the case hostname {case.hostname!r}."
            )
    for reference, read in state.network_reads.items():
        if read.case_reference not in state.cases:
            raise ValueError(
                f"network read {reference}: case_reference {read.case_reference!r} must name a mirrored case."
            )
    for reference, pin in state.documentation_pins.items():
        if pin.case_reference not in state.cases:
            raise ValueError(f"pin {reference}: case_reference {pin.case_reference!r} must name a mirrored case.")
    for reference, check in state.domain_checks.items():
        case = state.cases.get(check.case_reference)
        if case is None:
            raise ValueError(
                f"domain check {reference}: case_reference {check.case_reference!r} must name a mirrored case."
            )
        if check.hostname != case.hostname:
            raise ValueError(
                f"domain check {reference}: hostname {check.hostname!r} must equal the case hostname {case.hostname!r}."
            )
        if check.pre_change_read_reference not in state.domain_reads:
            raise ValueError(
                f"domain check {reference}: pre_change_read_reference {check.pre_change_read_reference!r} must name a domain read."
            )
        if check.network_read_reference not in state.network_reads:
            raise ValueError(
                f"domain check {reference}: network_read_reference {check.network_read_reference!r} must name a network read."
            )
