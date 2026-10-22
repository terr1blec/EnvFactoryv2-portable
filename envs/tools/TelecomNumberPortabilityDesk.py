from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class BillingAddress(BaseModel):
    """Street/city/state/ZIP address block for a subscriber account."""
    street: str = Field(..., description="Street address")
    city: str = Field(..., description="City")
    state: str = Field(..., description="State")
    zip: str = Field(..., description="ZIP code")


class PolicyWindows(BaseModel):
    """Policy windows controlling porting and filing deadlines."""
    simple_port_business_days: int = Field(default=1, ge=1, description="Business-day window for a simple port")
    complex_port_business_days: int = Field(default=4, ge=1, description="Business-day window for a complex port")
    losing_carrier_response_business_days: int = Field(default=1, ge=1, description="Window for the losing carrier to respond")
    verification_required: bool = Field(default=True, description="Whether customer authorization verification is required")
    dispute_filing_days: int = Field(default=30, ge=0, description="Days to file an erroneous-port dispute")
    number_utilization_filing_months: List[int] = Field(default=[9, 3], description="Months in which the utilization filing window opens")


class ProviderProfile(BaseModel):
    """Singleton identity and the only clock; every derived deadline computes against today."""
    provider_id: str = Field(..., description="Provider's own identifier")
    provider_name: str = Field(..., description="Legal name of the provider")
    spid: str = Field(..., pattern=r"^\d{4}$", description="4-digit Service Provider ID")
    ocn: str = Field(..., pattern=r"^\d{4,5}$", description="4-5 digit Operating Company Number")
    carrier_type: str = Field(default="voip", description="ilec, clec, wireless, voip, or cable")
    home_lata: str = Field(..., description="LATA of principal operations")
    policy_windows: PolicyWindows = Field(default=PolicyWindows(), description="Policy window settings")
    business_day_calendar: List[str] = Field(default=[], description="Holiday calendar (date strings) for business-day arithmetic")
    assigned_number_blocks: List[str] = Field(default=[], description="NPA-NXX block IDs this provider holds")


class Carrier(BaseModel):
    """A distinct service provider the desk transacts with; losing or gaining carrier on a port."""
    carrier_id: str = Field(..., description="Primary key")
    carrier_name: str = Field(..., description="Legal name")
    spid: str = Field(..., pattern=r"^\d{4}$", description="4-digit Service Provider ID")
    ocn: str = Field(..., pattern=r"^\d{4,5}$", description="4-5 digit Operating Company Number")
    carrier_type: str = Field(..., description="ilec, clec, wireless, voip, or cable")
    npa_nxx_served: List[str] = Field(default=[], description="Blocks the carrier serves")
    status: str = Field(default="active", description="active, suspended, or discontinued")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="Last update timestamp")


class NumberBlock(BaseModel):
    """One assigned NPA-NXX central-office block; the unit of number-utilization reporting."""
    block_id: str = Field(..., description="Primary key")
    npa_nxx: str = Field(..., pattern=r"^\d{7}$", description="7-digit block identifier")
    lata: str = Field(..., description="LATA of the block")
    ocn: str = Field(..., pattern=r"^\d{4,5}$", description="Operating Company Number")
    block_status: str = Field(default="assigned", description="assigned, reserved, or aging")
    number_count: int = Field(..., ge=1, description="Denominator for number-utilization")
    assigned_count: int = Field(default=0, ge=0, description="Numerator for number-utilization")
    portable: bool = Field(default=True, description="Whether the block has LRN-based LNP")


class TelephoneNumber(BaseModel):
    """One line record the provider serves; the atomic subject of porting."""
    number_id: str = Field(..., description="Primary key")
    telephone_number: str = Field(..., pattern=r"^\d{10}$", description="10-digit telephone number")
    number_block_id: str = Field(..., description="Owning block FK")
    npa_nxx: str = Field(..., pattern=r"^\d{7}$", description="Derived prefix of the number (first 7 digits)")
    subscriber_account_id: Optional[str] = Field(default=None, description="Owning account FK; null when unassigned")
    service_type: str = Field(..., description="wireless, wireline, voip, voip_var, or resale")
    status: str = Field(default="available", description="Number status")
    lrn: Optional[str] = Field(default=None, pattern=r"^\d{10}$", description="10-digit Location Routing Number; null if unassigned")
    port_request_id: Optional[str] = Field(default=None, description="In-flight port FK; cleared on terminal port states")
    port_in_history: List[dict] = Field(default=[], description="Immutable trail of port-in records")
    port_out_history: List[dict] = Field(default=[], description="Immutable trail of port-out records")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="Last update timestamp")


class SubscriberAccount(BaseModel):
    """The end-user whose numbers transact; the subject of porting authorization."""
    account_id: str = Field(..., description="Primary key")
    account_name: str = Field(..., description="Customer name")
    customer_type: str = Field(..., description="residential, business_small, or business_enterprise")
    service_type: str = Field(..., description="Same enum as TelephoneNumber.service_type")
    status: str = Field(default="active", description="active, suspended, or closed")
    billing_address: BillingAddress = Field(..., description="Street/city/state/ZIP address")
    numbers: List[str] = Field(default=[], description="Line record FKs owned by this account")
    port_auth_on_file: bool = Field(default=False, description="Whether authorization was verified for this account")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="Last update timestamp")


class VerificationRecord(BaseModel):
    """Proof the subscriber/losing carrier authorized the port (FCC verification duty)."""
    verification_id: str = Field(..., description="Primary key")
    port_request_id: str = Field(..., description="Owning port FK")
    method: str = Field(..., description="third_party, electronic, or written")
    status: str = Field(..., description="verified, failed, or not_required")
    verified_at: Optional[str] = Field(default=None, description="Timestamp when verification succeeded")
    verification_source: Optional[str] = Field(default=None, description="Third-party verifier or channel")
    engaged_number_called: Optional[str] = Field(default=None, description="Engaged-user check performed; masked in output")


class FirmOrderConfirmation(BaseModel):
    """The counterparty's confirmation of record."""
    foc_id: str = Field(..., description="Primary key")
    port_request_id: str = Field(..., description="Owning port FK")
    foc_number: str = Field(..., description="FOC reference")
    issued_at: str = Field(..., description="Timestamp when FOC was issued")
    by_carrier_id: str = Field(..., description="Issuing carrier (CAR-SELF or a counterparty)")
    completion_window: str = Field(..., description="Deadline carried in the FOC")
    direction: str = Field(..., description="port_in or port_out")


class Declination(BaseModel):
    """A refusal of a port request with an FCC-permitted reason."""
    declination_id: str = Field(..., description="Primary key")
    port_request_id: str = Field(..., description="Owning port FK")
    reason: str = Field(..., description="FCC-permitted declination reason")
    notes: Optional[str] = Field(default=None, description="Free text")
    issued_at: str = Field(..., description="Timestamp when declined")
    by_carrier_id: str = Field(..., description="Carrier that declined")


class Acknowledgement(BaseModel):
    """Acknowledgment of a port-out request."""
    ref: str = Field(..., description="Acknowledgment reference")
    issued_at: str = Field(..., description="Timestamp when acknowledged")


class PortRequest(BaseModel):
    """The central aggregate and state machine; carries the full LSR/FOC-shaped transaction."""
    port_request_id: str = Field(..., description="Primary key")
    direction: str = Field(..., description="port_in or port_out")
    status: str = Field(..., description="Port status per direction")
    telephone_number: str = Field(..., pattern=r"^\d{10}$", description="The number being ported")
    number_id: str = Field(..., description="Line record FK")
    number_block_id: str = Field(..., description="Owning block FK")
    npa_nxx: str = Field(..., pattern=r"^\d{7}$", description="Prefix of the number")
    subscriber_account_id: str = Field(..., description="Account the number belongs to / moves to")
    service_type: str = Field(..., description="Service class")
    scope: str = Field(..., description="simple or complex")
    gaining_carrier_id: Optional[str] = Field(default=None, description="Carrier taking the number; set for port-outs")
    losing_carrier_id: Optional[str] = Field(default=None, description="Carrier giving up the number; set for port-ins")
    request_reason: str = Field(..., description="From port_reasons vocabulary")
    requested_at: str = Field(..., description="Creation timestamp")
    due_at: str = Field(..., description="Derived: requested_at + business-day window by scope")
    verification: Optional[VerificationRecord] = Field(default=None, description="Embedded VerificationRecord")
    lsr_reference: Optional[str] = Field(default=None, description="LSR reference")
    foc: Optional[FirmOrderConfirmation] = Field(default=None, description="Embedded FirmOrderConfirmation")
    declination: Optional[Declination] = Field(default=None, description="Embedded Declination")
    acknowledgement: Optional[Acknowledgement] = Field(default=None, description="Embedded acknowledgment for port-outs")
    completed_at: Optional[str] = Field(default=None, description="Terminal timestamp")
    cancelled_at: Optional[str] = Field(default=None, description="Timestamp if cancelled")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")


class PortDispute(BaseModel):
    """An erroneous-port complaint and its resolution."""
    dispute_id: str = Field(..., description="Primary key")
    port_request_id: str = Field(..., description="Owning port FK")
    telephone_number: str = Field(..., pattern=r"^\d{10}$", description="The number subject to the dispute")
    reason: str = Field(..., description="From dispute_reasons vocabulary")
    status: str = Field(default="filed", description="filed, under_review, or resolved")
    filed_at: str = Field(..., description="Timestamp when filed")
    resolution: Optional[str] = Field(default=None, description="port_restored, upheld, or no_findings")
    resolved_at: Optional[str] = Field(default=None, description="Timestamp when resolved")
    notes: Optional[str] = Field(default=None, description="Free text")


class RegulatoryFiling(BaseModel):
    """One of the provider's own filing obligations."""
    filing_id: str = Field(..., description="Primary key")
    kind: str = Field(..., description="number_utilization, fcc_477, or e911_certification")
    period: str = Field(..., description="Reporting period, e.g., 2024H2")
    status: str = Field(default="draft", description="draft, filed, accepted, or rejected")
    due_date: str = Field(..., description="Derived semi-annual due date")
    submitted_at: Optional[str] = Field(default=None, description="Timestamp when submitted")
    confirmation_ref: Optional[str] = Field(default=None, description="FCC/NPAC confirmation")
    filed_blocks: List[str] = Field(default=[], description="Block FKs reported in the filing")
    utilization_pct: float = Field(default=0.0, ge=0, le=100, description="Computed utilization 0-100")


class DeskEvent(BaseModel):
    """Append-only audit ledger consumed by check_compliance."""
    event_id: str = Field(..., description="Primary key")
    kind: str = Field(..., description="Event kind")
    subject_type: str = Field(..., description="Owning record type")
    subject_id: str = Field(..., description="Owning record ID")
    created_at: str = Field(..., description="Timestamp")
    payload: dict = Field(default={}, description="Snapshot of the mutation")


def _seed_world() -> dict:
    """Build the default seed world: provider identity plus a small realistic fixture."""
    created = "2024-01-01T00:00:00Z"
    provider = ProviderProfile(
        provider_id="PROV-SELF",
        provider_name="Example Telecom",
        spid="1234",
        ocn="5678",
        carrier_type="voip",
        home_lata="224",
        policy_windows=PolicyWindows(),
        business_day_calendar=["2024-11-05"],
        assigned_number_blocks=["BLK-2125550", "BLK-2125551", "BLK-8477770"],
    )
    carriers = {
        "CAR-SELF": Carrier(
            carrier_id="CAR-SELF", carrier_name="Example Telecom", spid="1234",
            ocn="5678", carrier_type="voip", npa_nxx_served=["2125550", "2125551"],
            status="active", created_at=created, updated_at=created),
        "CAR-0110": Carrier(
            carrier_id="CAR-0110", carrier_name="Acme Regional LEC", spid="0110",
            ocn="9213", carrier_type="ilec", npa_nxx_served=["2125550"],
            status="active", created_at=created, updated_at=created),
        "CAR-0111": Carrier(
            carrier_id="CAR-0111", carrier_name="Delta Wireless", spid="0111",
            ocn="7312", carrier_type="wireless", npa_nxx_served=[],
            status="active", created_at=created, updated_at=created),
        "CAR-0230": Carrier(
            carrier_id="CAR-0230", carrier_name="Metro CMRS", spid="0230",
            ocn="7321", carrier_type="wireless", npa_nxx_served=[],
            status="suspended", created_at=created, updated_at=created),
        "CAR-3321": Carrier(
            carrier_id="CAR-3321", carrier_name="Veridian Landline", spid="3321",
            ocn="2245", carrier_type="ilec", npa_nxx_served=[],
            status="active", created_at=created, updated_at=created),
        "CAR-4010": Carrier(
            carrier_id="CAR-4010", carrier_name="Peak Mobile", spid="4010",
            ocn="3410", carrier_type="wireless", npa_nxx_served=[],
            status="active", created_at=created, updated_at=created),
        "CAR-5678": Carrier(
            carrier_id="CAR-5678", carrier_name="Horizon CLEC", spid="5678",
            ocn="8877", carrier_type="clec", npa_nxx_served=[],
            status="active", created_at=created, updated_at=created),
        "CAR-6101": Carrier(
            carrier_id="CAR-6101", carrier_name="Windmill VoIP", spid="6101",
            ocn="9990", carrier_type="voip", npa_nxx_served=[],
            status="active", created_at=created, updated_at=created),
        "CAR-7021": Carrier(
            carrier_id="CAR-7021", carrier_name="Cascade Interconnect", spid="7021",
            ocn="2811", carrier_type="clec", npa_nxx_served=[],
            status="active", created_at=created, updated_at=created),
        "CAR-4456": Carrier(
            carrier_id="CAR-4456", carrier_name="Piedmont Cable", spid="4456",
            ocn="6634", carrier_type="cable", npa_nxx_served=[],
            status="active", created_at=created, updated_at=created),
    }
    number_blocks = {
        "BLK-2125550": NumberBlock(
            block_id="BLK-2125550", npa_nxx="2125550", lata="224", ocn="9213",
            block_status="assigned", number_count=1000, assigned_count=3, portable=True),
        "BLK-2125551": NumberBlock(
            block_id="BLK-2125551", npa_nxx="2125551", lata="224", ocn="9213",
            block_status="assigned", number_count=1000, assigned_count=1, portable=True),
        "BLK-8477770": NumberBlock(
            block_id="BLK-8477770", npa_nxx="8477770", lata="384", ocn="5678",
            block_status="reserved", number_count=1000, assigned_count=0, portable=True),
    }
    accounts = {
        "ACC-2210": SubscriberAccount(
            account_id="ACC-2210", account_name="Jane Doe", customer_type="residential",
            service_type="wireless", status="active",
            billing_address=BillingAddress(street="1 Main St", city="New York",
                                           state="NY", zip="10001"),
            numbers=["NUM-2125550147", "NUM-2125550219"], port_auth_on_file=True,
            created_at=created, updated_at=created),
        "ACC-2211": SubscriberAccount(
            account_id="ACC-2211", account_name="Bob Smith", customer_type="business_small",
            service_type="wireline", status="active",
            billing_address=BillingAddress(street="2 Elm Ave", city="Trenton",
                                           state="NJ", zip="08608"),
            numbers=["NUM-2125550442"], port_auth_on_file=False,
            created_at=created, updated_at=created),
        "ACC-2212": SubscriberAccount(
            account_id="ACC-2212", account_name="Acme Widgets", customer_type="business_enterprise",
            service_type="voip", status="active",
            billing_address=BillingAddress(street="400 Corporate Dr", city="Boston",
                                           state="MA", zip="02110"),
            numbers=["NUM-2125551099"], port_auth_on_file=True,
            created_at=created, updated_at=created),
    }
    numbers = {
        "NUM-2125550147": TelephoneNumber(
            number_id="NUM-2125550147", telephone_number="2125550147",
            number_block_id="BLK-2125550", npa_nxx="2125550", subscriber_account_id="ACC-2210",
            service_type="wireless", status="active", lrn="2125550001",
            created_at=created, updated_at=created),
        "NUM-2125550219": TelephoneNumber(
            number_id="NUM-2125550219", telephone_number="2125550219",
            number_block_id="BLK-2125550", npa_nxx="2125550", subscriber_account_id="ACC-2210",
            service_type="wireless", status="active", lrn="2125550002",
            created_at=created, updated_at=created),
        "NUM-2125550442": TelephoneNumber(
            number_id="NUM-2125550442", telephone_number="2125550442",
            number_block_id="BLK-2125550", npa_nxx="2125550", subscriber_account_id="ACC-2211",
            service_type="wireline", status="active", lrn="2125550003",
            created_at=created, updated_at=created),
        "NUM-2125550311": TelephoneNumber(
            number_id="NUM-2125550311", telephone_number="2125550311",
            number_block_id="BLK-2125550", npa_nxx="2125550", subscriber_account_id=None,
            service_type="wireless", status="available", lrn=None,
            created_at=created, updated_at=created),
        "NUM-2125551099": TelephoneNumber(
            number_id="NUM-2125551099", telephone_number="2125551099",
            number_block_id="BLK-2125551", npa_nxx="2125551", subscriber_account_id="ACC-2212",
            service_type="voip", status="active", lrn="2125551001",
            created_at=created, updated_at=created),
    }
    return {
        "provider": provider,
        "carriers": carriers,
        "number_blocks": number_blocks,
        "numbers": numbers,
        "subscriber_accounts": accounts,
    }


class TelecomNumberPortabilityDeskState(BaseModel):
    """Top-level state model holding the complete desk state."""
    current_time: str = Field(default="2024-11-04T00:00:00Z", description="Current ISO-8601 timestamp (runtime-owned)")
    provider: ProviderProfile = Field(default_factory=lambda: _seed_world()["provider"], description="Singleton provider identity and clock")
    carriers: Dict[str, Carrier] = Field(default_factory=lambda: _seed_world()["carriers"], description="Counterparty carriers keyed by carrier_id")
    number_blocks: Dict[str, NumberBlock] = Field(default_factory=lambda: _seed_world()["number_blocks"], description="Provider blocks keyed by block_id")
    numbers: Dict[str, TelephoneNumber] = Field(default_factory=lambda: _seed_world()["numbers"], description="Line records keyed by number_id")
    subscriber_accounts: Dict[str, SubscriberAccount] = Field(default_factory=lambda: _seed_world()["subscriber_accounts"], description="Accounts keyed by account_id")
    port_requests: Dict[str, PortRequest] = Field(default={}, description="Port transactions keyed by port_request_id")
    disputes: Dict[str, PortDispute] = Field(default={}, description="Port disputes keyed by dispute_id")
    filings: Dict[str, RegulatoryFiling] = Field(default={}, description="Regulatory filings keyed by filing_id")
    events: List[DeskEvent] = Field(default=[], description="Append-only audit ledger")
    number_seq: int = Field(default=0, description="Counter for NUMBER ids")
    port_seq: int = Field(default=0, description="Counter for PORT ids")
    lsr_seq: int = Field(default=0, description="Counter for LSR references")
    ver_seq: int = Field(default=0, description="Counter for verification ids")
    foc_seq: int = Field(default=0, description="Counter for FOC ids")
    dec_seq: int = Field(default=0, description="Counter for declination ids")
    dispute_seq: int = Field(default=0, description="Counter for dispute ids")
    filing_seq: int = Field(default=0, description="Counter for filing ids")
    event_seq: int = Field(default=0, description="Counter for event ids")
    acknowledgement_seq: int = Field(default=0, description="Counter for acknowledgment refs")
    confirmation_seq: int = Field(default=0, description="Counter for filing confirmation refs")


DATABASE_SCHEMA = [
    BillingAddress,
    PolicyWindows,
    ProviderProfile,
    Carrier,
    NumberBlock,
    TelephoneNumber,
    SubscriberAccount,
    VerificationRecord,
    FirmOrderConfirmation,
    Declination,
    Acknowledgement,
    PortRequest,
    PortDispute,
    RegulatoryFiling,
    DeskEvent,
    TelecomNumberPortabilityDeskState,
]


AUTHORING_POLICY = {
    "seed": ["/provider", "/carriers", "/number_blocks", "/numbers", "/subscriber_accounts"],
    "advance": ["/port_requests", "/disputes", "/filings", "/events", "/numbers/*/status",
                "/numbers/*/port_request_id", "/numbers/*/subscriber_account_id",
                "/numbers/*/port_in_history", "/numbers/*/port_out_history",
                "/subscriber_accounts/*/numbers", "/subscriber_accounts/*/updated_at",
                "/number_blocks/*/assigned_count"],
    "protected": [
        "/provider/provider_id", "/provider/spid", "/provider/ocn",
        "/numbers/*/number_id", "/numbers/*/telephone_number",
        "/port_requests/*/port_request_id", "/port_requests/*/requested_at",
        "/numbers/*/created_at", "/subscriber_accounts/*/created_at",
    ],
    "collections": {
        "/carriers": {"key": "carrier_id"},
        "/number_blocks": {"key": "block_id"},
        "/numbers": {"key": "number_id", "counter": "/number_seq"},
        "/subscriber_accounts": {"key": "account_id"},
        "/port_requests": {"key": "port_request_id", "counter": "/port_seq"},
        "/disputes": {"key": "dispute_id", "counter": "/dispute_seq"},
        "/filings": {"key": "filing_id", "counter": "/filing_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    pass


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class TelecomNumberPortabilityDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TelecomNumberPortabilityDeskState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> date:
        return datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00")).date()

    def _add_business_days(self, base: date, days: int) -> date:
        """Add `days` business days to base using the provider's holiday calendar."""
        holidays = set(self.config.provider.business_day_calendar)
        result = base
        added = 0
        while added < days:
            result += timedelta(days=1)
            iso = result.isoformat()
            if result.weekday() >= 5 or iso in holidays:
                continue
            added += 1
        return result

    def _due_dt(self, requested_at: str, scope: str) -> str:
        """Compute due_at from requested_at + business-day window by scope."""
        req_dt = datetime.fromisoformat(requested_at.replace("Z", "+00:00"))
        base_date = req_dt.date()
        window = self.config.provider.policy_windows.simple_port_business_days
        if scope == "complex":
            window = self.config.provider.policy_windows.complex_port_business_days
        due_date = self._add_business_days(base_date, window)
        due_dt = datetime.combine(due_date, req_dt.time())
        return due_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _response_late(self, port: PortRequest) -> bool:
        """Whether today is past the losing-carrier response deadline."""
        window = self.config.provider.policy_windows.losing_carrier_response_business_days
        deadline = self._add_business_days(date.fromisoformat(port.requested_at[:10]), window)
        return self._today() > deadline

    def _scope_from_arrangement(self, competition: bool, loops: bool) -> str:
        """Derive simple/complex scope. An arrangement with loop/migration complexity is complex."""
        if competition or loops:
            return "complex"
        return "simple"

    def _event(self, kind: str, subject_type: str, subject_id: str, payload: dict) -> None:
        self.config.event_seq += 1
        self.config.events.append(DeskEvent(
            event_id=f"EVT-{self.config.event_seq:05d}",
            kind=kind,
            subject_type=subject_type,
            subject_id=subject_id,
            created_at=self._now(),
            payload=payload,
        ))

    def _next_port_id(self) -> str:
        self.config.port_seq += 1
        nid = f"PORT-{self.config.port_seq:06d}"
        while nid in self.config.port_requests:
            self.config.port_seq += 1
            nid = f"PORT-{self.config.port_seq:06d}"
        return nid

    def _err(self, code: str, message: str, fields: List[str]) -> dict:
        return {
            "error": {
                "code": code,
                "message": message,
                "fields": fields,
                "regulatory_basis": "47 CFR Part 52, Subpart C",
            }
        }

    def _port_body(self, port: PortRequest) -> dict:
        body = port.model_dump()
        if port.losing_carrier_id:
            c = self.config.carriers.get(port.losing_carrier_id)
            if c:
                body["losing_carrier"] = {
                    "carrier_id": c.carrier_id,
                    "spid": c.spid,
                    "ocn": c.ocn,
                    "carrier_name": c.carrier_name,
                    "carrier_type": c.carrier_type,
                }
        if port.gaining_carrier_id:
            c = self.config.carriers.get(port.gaining_carrier_id)
            if c:
                body["gaining_carrier"] = {
                    "carrier_id": c.carrier_id,
                    "spid": c.spid,
                    "ocn": c.ocn,
                    "carrier_name": c.carrier_name,
                    "carrier_type": c.carrier_type,
                }
        return body

    def _declination_reasons(self) -> set:
        return {"customer_not_subscriber", "subscriber_record_mismatch", "number_not_assigned",
                "number_not_portable", "incomplete_request", "invalid_information",
                "service_not_orderable", "duplicate_request", "non_responsive_request",
                "number_segregated"}

    def _release_from_account(self, number_id: str, keep_account_id: Optional[str]) -> None:
        """Remove number_id from accounts' numbers lists except keep_account_id."""
        for acct in self.config.subscriber_accounts.values():
            if acct.account_id == keep_account_id:
                continue
            if number_id in acct.numbers:
                acct.numbers.remove(number_id)
                acct.updated_at = self._now()

    def _business_days_between(self, start: date, end: date) -> int:
        """Number of business days between start and end (positive if end after start)."""
        holidays = set(self.config.provider.business_day_calendar)
        if end >= start:
            days = 0
            cur = start
            while cur < end:
                cur += timedelta(days=1)
                if cur.weekday() < 5 and cur.isoformat() not in holidays:
                    days += 1
            return days
        days = 0
        cur = end
        while cur < start:
            cur += timedelta(days=1)
            if cur.weekday() < 5 and cur.isoformat() not in holidays:
                days += 1
        return -days

    # ------------------------------------------------------------------
    # Setup / discovery
    # ------------------------------------------------------------------

    @tool
    def get_provider_profile(self) -> dict:
        """Read the provider's identity, policy windows, business-day calendar, and today.

        Args:
            None.

        Returns:
            The ProviderProfile body.
        """
        return self.config.provider.model_dump()

    @tool
    def get_reference_data(self, table: str, query: str = "", limit: int = 20) -> dict:
        """Resolve a controlled vocabulary (ports, reasons, statuses) before a write.

        Args:
            table: Name of the reference table.
            query: Free-text filter against item values.
            limit: Maximum items to return.

        Returns:
            The reference table items.
        """
        catalogue = {
            "declination_reasons": ["customer_not_subscriber", "subscriber_record_mismatch",
                                    "number_not_assigned", "number_not_portable",
                                    "incomplete_request", "invalid_information",
                                    "service_not_orderable", "duplicate_request",
                                    "non_responsive_request", "number_segregated"],
            "port_reasons": ["relocation", "bundled_services", "better_pricing",
                             "service_quality", "number_retention", "switch_carrier",
                             "scope_change", "repair_relief"],
            "service_types": ["wireless", "wireline", "voip", "voip_var", "resale"],
            "number_statuses": ["available", "reserved", "active", "port_pending_out",
                                "ported_out", "pending_port_in", "disconnected",
                                "terminal_invalid"],
            "port_scope": ["simple", "complex"],
            "dispute_reasons": ["erroneous_port", "unauthorized_activity",
                                "service_interruption", "customer_not_intended",
                                "duplicate_activity"],
            "verification_methods": ["third_party", "electronic", "written"],
            "filing_kinds": ["number_utilization", "fcc_477", "e911_certification"],
            "block_statuses": ["assigned", "reserved", "aging"],
            "port_directions": ["port_in", "port_out"],
            "port_statuses": ["submitted", "awaiting_verification", "in_progress",
                              "activated", "declined", "cancelled", "received",
                              "acknowledged", "completed"],
            "carrier_statuses": ["active", "suspended", "discontinued"],
            "carrier_types": ["ilec", "clec", "wireless", "voip", "cable"],
        }
        if table not in catalogue:
            return self._err("unknown_table",
                             f"Table '{table}' is not in the reference catalogue.",
                             ["table"])
        if limit < 1:
            return self._err("invalid_limit", f"limit must be >= 1, got {limit}.", ["limit"])
        items = catalogue[table]
        if query:
            items = [i for i in items if query.lower() in i.lower()]
        items = sorted(items)
        limited = items[:limit]
        return {"table": table, "total_results": len(items), "items": limited}

    @tool
    def list_carriers(self, carrier_type: Optional[str] = None, status: Optional[str] = None,
                      limit: int = 20) -> dict:
        """List Carrier counterparties matching optional filters, with cursor pagination.

        Args:
            carrier_type: Filter by carrier type.
            status: Filter by status.
            limit: Maximum items to return.

        Returns:
            Carriers, has_more flag, and next cursor.
        """
        if limit < 1:
            return self._err("invalid_limit", f"limit must be >= 1, got {limit}.", ["limit"])
        carriers = [c for c in self.config.carriers.values()]
        if carrier_type:
            carriers = [c for c in carriers if c.carrier_type == carrier_type]
        if status:
            carriers = [c for c in carriers if c.status == status]
        carriers = sorted(carriers, key=lambda c: c.carrier_id)
        sliced = carriers[:limit]
        return {
            "carriers": [c.model_dump() for c in sliced],
            "has_more": len(carriers) > limit,
            "next_cursor": carriers[limit].carrier_id if len(carriers) > limit else None,
        }

    @tool
    def list_number_blocks(self, block_status: Optional[str] = None, portable: Optional[bool] = None,
                           limit: int = 20) -> dict:
        """List the provider's blocks matching optional filters, with cursor pagination.

        Args:
            block_status: Filter by block status.
            portable: Filter by portability.
            limit: Maximum items to return.

        Returns:
            Number blocks, has_more flag, and next cursor.
        """
        if limit < 1:
            return self._err("invalid_limit", f"limit must be >= 1, got {limit}.", ["limit"])
        blocks = [b for b in self.config.number_blocks.values()]
        if block_status:
            blocks = [b for b in blocks if b.block_status == block_status]
        if portable is not None:
            blocks = [b for b in blocks if b.portable == portable]
        blocks = sorted(blocks, key=lambda b: b.block_id)
        sliced = blocks[:limit]
        return {
            "number_blocks": [b.model_dump() for b in sliced],
            "has_more": len(blocks) > limit,
            "next_cursor": blocks[limit].block_id if len(blocks) > limit else None,
        }

    @tool
    def list_numbers(self, telephone_number: Optional[str] = None, number_block_id: Optional[str] = None,
                     status: Optional[str] = None, subscriber_account_id: Optional[str] = None,
                     limit: int = 20) -> dict:
        """List line records matching optional filters, with cursor pagination.

        Args:
            telephone_number: Exact telephone number filter.
            number_block_id: Filter by owning block.
            status: Filter by number status.
            subscriber_account_id: Filter by owning account.
            limit: Maximum items to return.

        Returns:
            Numbers, has_more flag, and next cursor.
        """
        if limit < 1:
            return self._err("invalid_limit", f"limit must be >= 1, got {limit}.", ["limit"])
        nums = [n for n in self.config.numbers.values()]
        if telephone_number:
            nums = [n for n in nums if n.telephone_number == telephone_number]
        if number_block_id:
            nums = [n for n in nums if n.number_block_id == number_block_id]
        if status:
            nums = [n for n in nums if n.status == status]
        if subscriber_account_id:
            nums = [n for n in nums if n.subscriber_account_id == subscriber_account_id]
        nums = sorted(nums, key=lambda n: n.number_id)
        sliced = nums[:limit]
        return {
            "numbers": [n.model_dump() for n in sliced],
            "has_more": len(nums) > limit,
            "next_cursor": nums[limit].number_id if len(nums) > limit else None,
        }

    @tool
    def get_number(self, number_id: str) -> dict:
        """Full read of one TelephoneNumber with port history.

        Args:
            number_id: The number record ID.

        Returns:
            The full TelephoneNumber body.
        """
        num = self.config.numbers.get(number_id)
        if num is None:
            return self._err("not_found", f"Number {number_id} does not exist.", ["number_id"])
        return num.model_dump()

    @tool
    def list_subscriber_accounts(self, q: Optional[str] = None, status: Optional[str] = None,
                                 service_type: Optional[str] = None, limit: int = 20) -> dict:
        """List subscriber accounts matching optional filters, with cursor pagination.

        Args:
            q: Free-text search on account name.
            status: Filter by account status.
            service_type: Filter by service type.
            limit: Maximum items to return.

        Returns:
            Subscriber accounts, has_more flag, and next cursor.
        """
        if limit < 1:
            return self._err("invalid_limit", f"limit must be >= 1, got {limit}.", ["limit"])
        accts = [a for a in self.config.subscriber_accounts.values()]
        if q:
            accts = [a for a in accts if q.lower() in a.account_name.lower()]
        if status:
            accts = [a for a in accts if a.status == status]
        if service_type:
            accts = [a for a in accts if a.service_type == service_type]
        accts = sorted(accts, key=lambda a: a.account_id)
        sliced = accts[:limit]
        return {
            "subscriber_accounts": [a.model_dump() for a in sliced],
            "has_more": len(accts) > limit,
            "next_cursor": accts[limit].account_id if len(accts) > limit else None,
        }

    @tool
    def get_subscriber_account(self, account_id: str) -> dict:
        """Read one account with its numbers and port_auth_on_file.

        Args:
            account_id: The account record ID.

        Returns:
            The full SubscriberAccount body.
        """
        acct = self.config.subscriber_accounts.get(account_id)
        if acct is None:
            return self._err("not_found", f"Account {account_id} does not exist.", ["account_id"])
        return acct.model_dump()

    # ------------------------------------------------------------------
    # Port-in
    # ------------------------------------------------------------------

    @tool
    def create_port_in_request(self, telephone_number: str, subscriber_account_id: str,
                               losing_carrier_id: str, service_type: str, request_reason: str,
                               complex_flag: bool = False) -> dict:
        """Create a port-in against a losing carrier for a subscriber's number.

        Args:
            telephone_number: The 10-digit number being ported in.
            subscriber_account_id: The target account ID.
            losing_carrier_id: The losing carrier offering up the number.
            service_type: Service class.
            request_reason: From port_reasons vocabulary.
            complex_flag: When true, marks the port as complex.

        Returns:
            The created PortRequest body.
        """
        acct = self.config.subscriber_accounts.get(subscriber_account_id)
        if acct is None:
            return self._err("subscriber_inactive",
                             f"Account {subscriber_account_id} does not exist.", ["subscriber_account_id"])
        if acct.status != "active":
            return self._err("subscriber_inactive",
                             f"Account {subscriber_account_id} is not active.", ["subscriber_account_id"])
        carrier = self.config.carriers.get(losing_carrier_id)
        if carrier is None or carrier.status != "active":
            return self._err("carrier_inactive",
                             f"Losing carrier {losing_carrier_id} is not active.", ["losing_carrier_id"])
        num = next((n for n in self.config.numbers.values()
                    if n.telephone_number == telephone_number), None)
        if num is None:
            return self._err("number_not_assignable",
                             f"Number {telephone_number} does not exist in the provider's inventory.",
                             ["telephone_number"])
        if num.port_request_id is not None:
            return self._err("port_invalid_state",
                             f"Number {telephone_number} already has an in-flight port.",
                             ["telephone_number"])
        scope = "complex" if complex_flag else "simple"
        if service_type not in ("wireless", "wireline", "voip", "voip_var", "resale"):
            return self._err("invalid_service_type",
                             f"service_type '{service_type}' is not a valid service type.",
                             ["service_type"])
        if request_reason not in ("relocation", "bundled_services", "better_pricing",
                                  "service_quality", "number_retention", "switch_carrier",
                                  "scope_change", "repair_relief"):
            return self._err("invalid_request_reason",
                             f"request_reason '{request_reason}' is not in the port_reasons vocabulary.",
                             ["request_reason"])
        self.config.lsr_seq += 1
        lsr = f"LSR-2024{self.config.lsr_seq:04d}"
        port_id = self._next_port_id()
        requested_at = self._now()
        due_at = self._due_dt(requested_at, scope)
        port = PortRequest(
            port_request_id=port_id,
            direction="port_in",
            status="submitted",
            telephone_number=num.telephone_number,
            number_id=num.number_id,
            number_block_id=num.number_block_id,
            npa_nxx=num.npa_nxx,
            subscriber_account_id=subscriber_account_id,
            service_type=service_type,
            scope=scope,
            losing_carrier_id=losing_carrier_id,
            request_reason=request_reason,
            requested_at=requested_at,
            due_at=due_at,
            lsr_reference=lsr,
            created_at=requested_at,
            updated_at=requested_at,
        )
        num.port_request_id = port_id
        num.status = "pending_port_in"
        num.updated_at = requested_at
        self.config.port_requests[port_id] = port
        self._event("port_created", "PortRequest", port_id, {"direction": "port_in", "scope": scope})
        return self._port_body(port)

    @tool
    def verify_authorization(self, port_request_id: str, method: str,
                             verification_source: Optional[str] = None,
                             engaged_number: Optional[str] = None) -> dict:
        """Record the customer-authorization VerificationRecord via a sanctioned method.

        Args:
            port_request_id: The port request ID.
            method: third_party, electronic, or written.
            verification_source: Third-party verifier or validation channel (required for third_party).
            engaged_number: Engaged-user check number, if performed.

        Returns:
            The VerificationRecord body.
        """
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        if port.direction != "port_in":
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is not a port-in and cannot be verified.",
                             ["port_request_id"])
        if port.status not in ("submitted", "awaiting_verification", "in_progress"):
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is not in a verifiable state.",
                             ["port_request_id"])
        if method not in ("third_party", "electronic", "written"):
            return self._err("invalid_verification_method",
                             f"method must be third_party, electronic, or written, got '{method}'.",
                             ["method"])
        self.config.ver_seq += 1
        ver_id = f"VER-{self.config.ver_seq:03d}"
        status = "verified"
        if method == "third_party" and not verification_source:
            status = "failed"
        ver = VerificationRecord(
            verification_id=ver_id,
            port_request_id=port.port_request_id,
            method=method,
            status=status,
            verified_at=self._now() if status == "verified" else None,
            verification_source=verification_source,
            engaged_number_called=engaged_number,
        )
        port.verification = ver
        if status == "failed":
            port.status = "declined"
            port.completed_at = self._now()
            self.config.dec_seq += 1
            port.declination = Declination(
                declination_id=f"DEC-{self.config.dec_seq:03d}",
                port_request_id=port.port_request_id,
                reason="non_responsive_request",
                issued_at=self._now(),
                by_carrier_id="CAR-SELF",
            )
            num = self.config.numbers.get(port.number_id)
            if num:
                num.port_request_id = None
                num.status = "available"
                num.updated_at = self._now()
        else:
            if port.status == "submitted":
                port.status = "awaiting_verification"
        port.updated_at = self._now()
        self._event("verification_recorded", "PortRequest", port.port_request_id,
                    {"verification_id": ver_id, "status": status})
        return ver.model_dump()

    @tool
    def receive_losing_carrier_response(self, port_request_id: str, response_type: str,
                                        foc_number: Optional[str] = None,
                                        declination_reason: Optional[str] = None,
                                        notes: Optional[str] = None) -> dict:
        """Record the losing carrier's FOC or declination as it arrives.

        Args:
            port_request_id: The port request ID.
            response_type: foc or decline.
            foc_number: FOC reference, required when response_type=foc.
            declination_reason: FCC-permitted reason, required when response_type=decline.
            notes: Free text for the declination.

        Returns:
            The updated PortRequest body.
        """
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        if port.direction != "port_in":
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is not a port-in.", ["port_request_id"])
        if port.status in ("activated", "declined", "cancelled"):
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is already terminal.", ["port_request_id"])
        if response_type not in ("foc", "decline"):
            return self._err("port_invalid_state",
                             f"response_type must be 'foc' or 'decline', got '{response_type}'.",
                             ["response_type"])
        if self._response_late(port):
            return self._err("response_late",
                             "The losing carrier response arrived after the losing-carrier response window.",
                             ["port_request_id"])
        if response_type == "foc":
            if not foc_number:
                return self._err("port_invalid_state",
                                 "foc_number is required when response_type=foc.",
                                 ["foc_number"])
            self.config.foc_seq += 1
            foc = FirmOrderConfirmation(
                foc_id=f"FOC-{self.config.foc_seq:02d}",
                port_request_id=port.port_request_id,
                foc_number=foc_number,
                issued_at=self._now(),
                by_carrier_id=port.losing_carrier_id,
                completion_window=port.due_at,
                direction="port_in",
            )
            port.foc = foc
            port.status = "in_progress"
            self._event("foc_issued", "PortRequest", port.port_request_id,
                        {"by_carrier_id": port.losing_carrier_id})
        else:
            if not declination_reason or declination_reason not in self._declination_reasons():
                return self._err("invalid_declination_reason",
                                 f"Reason '{declination_reason}' is not an FCC-permitted declination ground.",
                                 ["declination_reason"])
            self.config.dec_seq += 1
            dec = Declination(
                declination_id=f"DEC-{self.config.dec_seq:03d}",
                port_request_id=port.port_request_id,
                reason=declination_reason,
                notes=notes,
                issued_at=self._now(),
                by_carrier_id=port.losing_carrier_id,
            )
            port.declination = dec
            port.status = "declined"
            port.completed_at = self._now()
            num = self.config.numbers.get(port.number_id)
            if num:
                num.port_request_id = None
                num.status = "available"
                num.updated_at = self._now()
            self._event("port_declined", "PortRequest", port.port_request_id,
                        {"reason": declination_reason})
        port.updated_at = self._now()
        return self._port_body(port)

    @tool
    def activate_ported_number(self, port_request_id: str) -> dict:
        """Complete the port-in on a received FOC within due_at; moves the number to active.

        Args:
            port_request_id: The port request ID.

        Returns:
            The updated TelephoneNumber body.
        """
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        if port.direction != "port_in":
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is not a port-in.", ["port_request_id"])
        if port.status in ("activated", "declined", "cancelled"):
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is already terminal.", ["port_request_id"])
        if port.foc is None or port.verification is None or port.verification.status != "verified":
            return self._err("port_invalid_state",
                             "activate_ported_number requires the losing carrier to have issued a "
                             "Firm Order Confirmation and the authorization to be verified.",
                             ["port_request_id"])
        if self._today() > date.fromisoformat(port.due_at[:10]):
            return self._err("port_overdue",
                             f"The {port.scope} port activation window has elapsed.", ["port_request_id"])
        num = self.config.numbers.get(port.number_id)
        if num is None:
            return self._err("not_found", f"Number {port.number_id} does not exist.", ["number_id"])
        self._release_from_account(num.number_id, port.subscriber_account_id)
        num.subscriber_account_id = port.subscriber_account_id
        num.status = "active"
        num.port_request_id = None
        num.updated_at = self._now()
        num.port_in_history.append({
            "port_request_id": port.port_request_id,
            "ported_on": self._now(),
            "gaining_carrier_id": "CAR-SELF",
        })
        acct = self.config.subscriber_accounts.get(port.subscriber_account_id)
        if acct and num.number_id not in acct.numbers:
            acct.numbers.append(num.number_id)
            acct.updated_at = self._now()
        block = self.config.number_blocks.get(num.number_block_id)
        if block:
            block.assigned_count += 1
        port.status = "activated"
        port.completed_at = self._now()
        port.updated_at = self._now()
        self._event("port_activated", "PortRequest", port.port_request_id,
                    {"number_id": num.number_id})
        return num.model_dump()

    @tool
    def cancel_port_request(self, port_request_id: str, reason: str) -> dict:
        """Withdraw a pre-completion port-in; recovery path.

        Args:
            port_request_id: The port request ID.
            reason: Cancellation reason, free text.

        Returns:
            The updated PortRequest body.
        """
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        if port.status in ("activated", "declined", "cancelled"):
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is already terminal and cannot be cancelled.",
                             ["port_request_id"])
        port.status = "cancelled"
        port.cancelled_at = self._now()
        port.updated_at = self._now()
        num = self.config.numbers.get(port.number_id)
        if num:
            num.port_request_id = None
            if num.status == "pending_port_in":
                num.status = "available"
            num.updated_at = self._now()
        self._event("port_cancelled", "PortRequest", port.port_request_id, {"reason": reason})
        return self._port_body(port)

    # ------------------------------------------------------------------
    # Port-out
    # ------------------------------------------------------------------

    @tool
    def receive_port_out_request(self, gaining_carrier_id: str, telephone_number: str,
                                 subscriber_account_id: str, request_reason: str,
                                 lsr_reference: Optional[str] = None) -> dict:
        """Accept an inbound request from a gaining carrier for one of our active portable numbers.

        Args:
            gaining_carrier_id: The gaining carrier requesting the number.
            telephone_number: The number being ported out.
            subscriber_account_id: The account that currently owns the number.
            request_reason: From port_reasons vocabulary.
            lsr_reference: LSR reference from the gaining carrier; optional.

        Returns:
            The created PortRequest body.
        """
        carrier = self.config.carriers.get(gaining_carrier_id)
        if carrier is None or carrier.status != "active":
            return self._err("carrier_inactive",
                             f"Gaining carrier {gaining_carrier_id} is not active.", ["gaining_carrier_id"])
        num = next((n for n in self.config.numbers.values()
                    if n.telephone_number == telephone_number), None)
        if num is None:
            return self._err("number_not_portable",
                             f"Number {telephone_number} is not portable (LRN-based LNP not provisioned).",
                             ["telephone_number"])
        block = self.config.number_blocks.get(num.number_block_id)
        if num.status != "active" or (block is not None and not block.portable):
            return self._err("number_not_portable",
                             f"Number {telephone_number} is not portable (LRN-based LNP not provisioned).",
                             ["telephone_number"])
        if num.port_request_id is not None:
            return self._err("port_invalid_state",
                             f"Number {telephone_number} already has an in-flight port.",
                             ["telephone_number"])
        acct = self.config.subscriber_accounts.get(subscriber_account_id)
        if acct is None or acct.status != "active" or num.subscriber_account_id != subscriber_account_id:
            return self._err("subscriber_record_mismatch",
                             "The subscriber account record does not match the port request details.",
                             ["subscriber_account_id"])
        scope = self._scope_from_arrangement(competition=False, loops=False)
        if request_reason not in ("relocation", "bundled_services", "better_pricing",
                                  "service_quality", "number_retention", "switch_carrier",
                                  "scope_change", "repair_relief"):
            return self._err("invalid_request_reason",
                             f"request_reason '{request_reason}' is not in the port_reasons vocabulary.",
                             ["request_reason"])
        port_id = self._next_port_id()
        requested_at = self._now()
        due_at = self._due_dt(requested_at, scope)
        port = PortRequest(
            port_request_id=port_id,
            direction="port_out",
            status="received",
            telephone_number=num.telephone_number,
            number_id=num.number_id,
            number_block_id=num.number_block_id,
            npa_nxx=num.npa_nxx,
            subscriber_account_id=subscriber_account_id,
            service_type=num.service_type,
            scope=scope,
            gaining_carrier_id=gaining_carrier_id,
            request_reason=request_reason,
            requested_at=requested_at,
            due_at=due_at,
            lsr_reference=lsr_reference,
            created_at=requested_at,
            updated_at=requested_at,
        )
        num.port_request_id = port_id
        num.status = "port_pending_out"
        num.updated_at = requested_at
        self.config.port_requests[port_id] = port
        self._event("port_created", "PortRequest", port_id, {"direction": "port_out", "scope": scope})
        return self._port_body(port)

    @tool
    def validate_and_acknowledge_port_out(self, port_request_id: str, acknowledgement_ref: str) -> dict:
        """Validate the number and subscriber again and issue the acknowledgment.

        Args:
            port_request_id: The port request ID.
            acknowledgement_ref: Acknowledgment reference string.

        Returns:
            The updated PortRequest body.
        """
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        if port.direction != "port_out":
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is not a port-out.", ["port_request_id"])
        if port.status in ("completed", "declined"):
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is already terminal.", ["port_request_id"])
        if port.status != "received":
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is not in a state that can be acknowledged.",
                             ["port_request_id"])
        num = self.config.numbers.get(port.number_id)
        acct = self.config.subscriber_accounts.get(port.subscriber_account_id)
        block = self.config.number_blocks.get(num.number_block_id) if num else None
        if (num is None or
                (block is not None and not block.portable) or
                acct is None or not acct.port_auth_on_file or
                num.subscriber_account_id != port.subscriber_account_id):
            port.status = "declined"
            port.completed_at = self._now()
            self.config.dec_seq += 1
            port.declination = Declination(
                declination_id=f"DEC-{self.config.dec_seq:03d}",
                port_request_id=port.port_request_id,
                reason="non_responsive_request",
                issued_at=self._now(),
                by_carrier_id="CAR-SELF",
            )
            if num:
                num.port_request_id = None
                num.status = "active"
                num.updated_at = self._now()
            port.updated_at = self._now()
            self._event("port_declined", "PortRequest", port.port_request_id,
                        {"reason": "non_responsive_request"})
            return self._port_body(port)
        self.config.acknowledgement_seq += 1
        port.acknowledgement = Acknowledgement(
            ref=acknowledgement_ref,
            issued_at=self._now(),
        )
        port.status = "acknowledged"
        port.updated_at = self._now()
        self._event("port_acknowledged", "PortRequest", port.port_request_id,
                    {"ref": acknowledgement_ref})
        return self._port_body(port)

    @tool
    def complete_port_out(self, port_request_id: str, foc_number: str) -> dict:
        """Issue our FOC and release the number; the terminal port-out advance.

        Args:
            port_request_id: The port request ID.
            foc_number: FOC reference to issue.

        Returns:
            Updated TelephoneNumber and PortRequest bodies.
        """
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        if port.direction != "port_out":
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is not a port-out.", ["port_request_id"])
        if port.status in ("completed", "declined"):
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is already terminal.", ["port_request_id"])
        if port.status != "acknowledged":
            return self._err("port_invalid_state",
                             f"Port {port_request_id} must be acknowledged before completing.",
                             ["port_request_id"])
        if self._response_late(port):
            return self._err("port_overdue",
                             "The port-out response window (1 business day) has elapsed.",
                             ["port_request_id"])
        num = self.config.numbers.get(port.number_id)
        if num is None:
            return self._err("not_found", f"Number {port.number_id} does not exist.", ["number_id"])
        self.config.foc_seq += 1
        foc = FirmOrderConfirmation(
            foc_id=f"FOC-{self.config.foc_seq:02d}",
            port_request_id=port.port_request_id,
            foc_number=foc_number,
            issued_at=self._now(),
            by_carrier_id="CAR-SELF",
            completion_window=port.due_at,
            direction="port_out",
        )
        port.foc = foc
        port.status = "completed"
        port.completed_at = self._now()
        port.updated_at = self._now()
        num.subscriber_account_id = None
        num.status = "ported_out"
        num.port_request_id = None
        num.updated_at = self._now()
        num.port_out_history.append({
            "port_request_id": port.port_request_id,
            "ported_on": self._now(),
            "gaining_carrier_id": port.gaining_carrier_id,
        })
        self._release_from_account(num.number_id, None)
        block = self.config.number_blocks.get(num.number_block_id)
        if block and block.assigned_count > 0:
            block.assigned_count -= 1
        self._event("port_completed", "PortRequest", port.port_request_id,
                    {"number_id": num.number_id})
        return {"port_request": self._port_body(port), "telephone_number": num.model_dump()}

    @tool
    def decline_port_out(self, port_request_id: str, reason: str, notes: Optional[str] = None) -> dict:
        """Decline a port-out on an FCC-permitted ground; the terminal rejection for a losing carrier.

        Args:
            port_request_id: The port request ID.
            reason: FCC-permitted declination reason.
            notes: Free text notes.

        Returns:
            The updated PortRequest body.
        """
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        if port.direction != "port_out":
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is not a port-out.", ["port_request_id"])
        if port.status in ("completed", "declined"):
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is already terminal.", ["port_request_id"])
        if reason not in self._declination_reasons():
            return self._err("invalid_declination_reason",
                             f"Reason '{reason}' is not an FCC-permitted declination ground.",
                             ["reason"])
        if self._response_late(port):
            return self._err("port_overdue",
                             "The port-out response window (1 business day) has elapsed.",
                             ["port_request_id"])
        self.config.dec_seq += 1
        port.declination = Declination(
            declination_id=f"DEC-{self.config.dec_seq:03d}",
            port_request_id=port.port_request_id,
            reason=reason,
            notes=notes,
            issued_at=self._now(),
            by_carrier_id="CAR-SELF",
        )
        port.status = "declined"
        port.completed_at = self._now()
        port.updated_at = self._now()
        num = self.config.numbers.get(port.number_id)
        if num:
            num.port_request_id = None
            num.status = "active"
            num.updated_at = self._now()
        self._event("port_declined", "PortRequest", port.port_request_id, {"reason": reason})
        return self._port_body(port)

    # ------------------------------------------------------------------
    # Port discovery
    # ------------------------------------------------------------------

    @tool
    def get_port_request(self, port_request_id: str) -> dict:
        """Full read of one PortRequest with embedded verification, FOC, and declination.

        Args:
            port_request_id: The port request ID.

        Returns:
            The full PortRequest body.
        """
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        return self._port_body(port)

    @tool
    def list_port_requests(self, direction: Optional[str] = None, status: Optional[str] = None,
                           scope: Optional[str] = None, due_before: Optional[str] = None,
                           limit: int = 20) -> dict:
        """List port request summaries matching optional filters, with cursor pagination.

        Args:
            direction: Filter by direction.
            status: Filter by status.
            scope: Filter by scope.
            due_before: Filter by due_at before this datetime.
            limit: Maximum items to return.

        Returns:
            Port request summaries, has_more, and next cursor.
        """
        if limit < 1:
            return self._err("invalid_limit", f"limit must be >= 1, got {limit}.", ["limit"])
        ports = [p for p in self.config.port_requests.values()]
        if direction:
            ports = [p for p in ports if p.direction == direction]
        if status:
            ports = [p for p in ports if p.status == status]
        if scope:
            ports = [p for p in ports if p.scope == scope]
        if due_before:
            ports = [p for p in ports if p.due_at < due_before]
        ports = sorted(ports, key=lambda p: (p.due_at, p.port_request_id))
        sliced = ports[:limit]
        summaries = []
        today = self._today()
        for p in sliced:
            summaries.append({
                "port_request_id": p.port_request_id,
                "telephone_number": p.telephone_number,
                "direction": p.direction,
                "status": p.status,
                "scope": p.scope,
                "due_at": p.due_at,
                "business_days_remaining": self._business_days_between(today,
                                                                       date.fromisoformat(p.due_at[:10])),
            })
        return {
            "port_requests": summaries,
            "has_more": len(ports) > limit,
            "next_cursor": ports[limit].port_request_id if len(ports) > limit else None,
        }

    # ------------------------------------------------------------------
    # Disputes / erroneous ports
    # ------------------------------------------------------------------

    @tool
    def file_port_dispute(self, port_request_id: str, reason: str, notes: Optional[str] = None) -> dict:
        """Open an erroneous-port dispute on a completed port.

        Args:
            port_request_id: The completed port request ID.
            reason: From dispute_reasons vocabulary.
            notes: Free text notes.

        Returns:
            The created PortDispute body.
        """
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        if port.status not in ("activated", "completed", "declined", "cancelled"):
            return self._err("port_invalid_state",
                             f"Port {port_request_id} is not terminal and cannot be disputed.",
                             ["port_request_id"])
        basis = port.completed_at or port.requested_at
        basis_date = date.fromisoformat(basis[:10])
        window_days = self.config.provider.policy_windows.dispute_filing_days
        if (self._today() - basis_date).days > window_days:
            return self._err(
                "dispute_window_elapsed",
                f"Dispute filing window of {window_days} days has elapsed for port {port_request_id}.",
                ["port_request_id"])
        # Prevent duplicate open disputes on the same port.
        existing = [d for d in self.config.disputes.values()
                    if d.port_request_id == port_request_id and d.status != "resolved"]
        if existing:
            return self._err("dispute_invalid_state",
                             f"A dispute already exists for port {port_request_id}.", ["port_request_id"])
        self.config.dispute_seq += 1
        dispute = PortDispute(
            dispute_id=f"DSP-{self.config.dispute_seq:03d}",
            port_request_id=port.port_request_id,
            telephone_number=port.telephone_number,
            reason=reason,
            status="filed",
            filed_at=self._now(),
            notes=notes,
        )
        self.config.disputes[dispute.dispute_id] = dispute
        self._event("dispute_filed", "PortDispute", dispute.dispute_id,
                    {"port_request_id": port_request_id, "reason": reason})
        return dispute.model_dump()

    @tool
    def resolve_port_dispute(self, dispute_id: str, resolution: str, notes: Optional[str] = None) -> dict:
        """Adjudicate the dispute.

        Args:
            dispute_id: The dispute ID.
            resolution: port_restored, upheld, or no_findings.
            notes: Free text notes.

        Returns:
            The updated PortDispute body.
        """
        dispute = self.config.disputes.get(dispute_id)
        if dispute is None:
            return self._err("not_found", f"Dispute {dispute_id} does not exist.", ["dispute_id"])
        if dispute.status == "resolved":
            return self._err("dispute_invalid_state",
                             f"Dispute {dispute_id} is already resolved and cannot be re-adjudicated.",
                             ["dispute_id"])
        if resolution not in ("port_restored", "upheld", "no_findings"):
            return self._err("dispute_invalid_state",
                             f"Resolution must be port_restored, upheld, or no_findings.", ["resolution"])
        dispute.status = "resolved"
        dispute.resolution = resolution
        dispute.resolved_at = self._now()
        dispute.notes = notes
        self._event("dispute_resolved", "PortDispute", dispute.dispute_id,
                    {"resolution": resolution})
        return dispute.model_dump()

    @tool
    def restore_number(self, port_request_id: str, target_account_id: str) -> dict:
        """Reverse a port found erroneous; return the number to its rightful subscriber.

        Args:
            port_request_id: The disputed port request ID.
            target_account_id: The rightful subscriber account to restore the number to.

        Returns:
            Updated TelephoneNumber and new compensating PortRequest bodies.
        """
        dispute = next((d for d in self.config.disputes.values()
                        if d.port_request_id == port_request_id and
                        d.status == "resolved" and d.resolution == "port_restored"), None)
        if dispute is None:
            return self._err("dispute_not_resolved",
                             f"Dispute for port {port_request_id} must be resolved with "
                             "resolution=port_restored before restore.", ["port_request_id"])
        port = self.config.port_requests.get(port_request_id)
        if port is None:
            return self._err("not_found", f"Port {port_request_id} does not exist.", ["port_request_id"])
        num = self.config.numbers.get(port.number_id)
        if num is None:
            return self._err("not_found", f"Number {port.number_id} does not exist.", ["number_id"])
        target = self.config.subscriber_accounts.get(target_account_id)
        if target is None or target.status != "active":
            return self._err("subscriber_inactive",
                             f"Target account {target_account_id} is not active.", ["target_account_id"])
        self._release_from_account(num.number_id, target_account_id)
        num.subscriber_account_id = target_account_id
        num.status = "active"
        num.port_request_id = None
        num.updated_at = self._now()
        if num.number_id not in target.numbers:
            target.numbers.append(num.number_id)
            target.updated_at = self._now()
        port_id = self._next_port_id()
        requested_at = self._now()
        scope = "simple"
        due_at = self._due_dt(requested_at, scope)
        self.config.lsr_seq += 1
        lsr = f"LSR-2024{self.config.lsr_seq:04d}"
        comp = PortRequest(
            port_request_id=port_id,
            direction="port_in",
            status="submitted",
            telephone_number=num.telephone_number,
            number_id=num.number_id,
            number_block_id=num.number_block_id,
            npa_nxx=num.npa_nxx,
            subscriber_account_id=target_account_id,
            service_type=num.service_type,
            scope=scope,
            losing_carrier_id=port.gaining_carrier_id or "CAR-0110",
            request_reason="number_retention",
            requested_at=requested_at,
            due_at=due_at,
            lsr_reference=lsr,
            created_at=requested_at,
            updated_at=requested_at,
        )
        num.port_request_id = port_id
        num.status = "pending_port_in"
        self.config.port_requests[port_id] = comp
        self._event("number_restored", "PortRequest", port_id,
                    {"number_id": num.number_id, "target_account_id": target_account_id})
        return {"telephone_number": num.model_dump(), "port_request": self._port_body(comp)}

    # ------------------------------------------------------------------
    # Regulatory
    # ------------------------------------------------------------------

    @tool
    def submit_number_utilization_filing(self, period: str, as_of: Optional[str] = None) -> dict:
        """File the semi-annual number-utilization report for the provider's blocks.

        Args:
            period: Reporting period, e.g., 2026H1.
            as_of: As-of date for computation; defaults to today.

        Returns:
            The filed RegulatoryFiling body.
        """
        match = re.match(r"^(\d{4})H([12])$", period)
        if not match:
            return self._err("filing_incomplete",
                             f"Period '{period}' must be of the form YYYYH1 or YYYYH2.", ["period"])
        year = int(match.group(1))
        half = match.group(2)
        # Statutory window: the report covers the close of the reported half and is due
        # 30 September of YYYY for YYYYH1, 31 March of YYYY+1 for YYYYH2.
        try:
            if half == "1":
                opened_on = date(year, 6, 30)
                due_date = f"{year}-09-30"
            else:
                opened_on = date(year, 12, 31)
                due_date = f"{year + 1}-03-31"
        except ValueError:
            return self._err("filing_incomplete",
                             f"Period '{period}' must be of the form YYYYH1 or YYYYH2.", ["period"])
        as_of_date: Optional[date] = None
        if as_of:
            try:
                as_of_date = date.fromisoformat(as_of)
            except ValueError:
                as_of_date = None
            if as_of_date is None:
                try:
                    as_of_date = datetime.fromisoformat(as_of.replace("Z", "+00:00")).date()
                except ValueError:
                    as_of_date = None
            if as_of_date is None:
                return self._err("invalid_date",
                                 f"as_of '{as_of}' is not a valid calendar date.",
                                 ["as_of"])
        else:
            as_of_date = self._today()
        if as_of_date < opened_on or as_of_date > date.fromisoformat(due_date):
            if as_of_date < opened_on:
                message = (f"The {period} filing window is not open; the report covers through "
                           f"{opened_on.isoformat()} and is due {due_date}.")
            else:
                message = f"The {period} filing window closed on {due_date}."
            return self._err("filing_outside_window", message, ["period"])
        blocks = sorted(self.config.number_blocks.values(), key=lambda b: b.block_id)
        filed_blocks = [b.block_id for b in blocks]
        total_num = sum(b.number_count for b in blocks)
        total_assigned = sum(b.assigned_count for b in blocks)
        utilization = (total_assigned / total_num * 100.0) if total_num else 0.0
        existing = sorted(
            (f for f in self.config.filings.values()
             if f.kind == "number_utilization" and f.period == period),
            key=lambda f: f.filing_id,
        )
        filing = next((f for f in existing if f.status in ("draft", "rejected")), None)
        if filing is None:
            committed = next((f for f in existing if f.status in ("filed", "accepted")), None)
            if committed is not None:
                return committed.model_dump()
            self.config.filing_seq += 1
            new_id = f"FIL-{self.config.filing_seq:03d}"
            while new_id in self.config.filings:
                self.config.filing_seq += 1
                new_id = f"FIL-{self.config.filing_seq:03d}"
            filing = RegulatoryFiling(
                filing_id=new_id,
                kind="number_utilization",
                period=period,
                status="draft",
                due_date=due_date,
                filed_blocks=[],
                utilization_pct=0.0,
            )
            self.config.filings[filing.filing_id] = filing
        self.config.confirmation_seq += 1
        filing.status = "filed"
        filing.due_date = due_date
        filing.submitted_at = self._now()
        filing.confirmation_ref = f"NPR-{884210 + self.config.confirmation_seq}"
        filing.filed_blocks = filed_blocks
        filing.utilization_pct = round(utilization, 1)
        self._event("filing_submitted", "RegulatoryFiling", filing.filing_id,
                    {"period": period, "utilization_pct": filing.utilization_pct})
        return filing.model_dump()

    @tool
    def list_regulatory_filings(self, kind: Optional[str] = None, status: Optional[str] = None,
                                period: Optional[str] = None, limit: int = 20) -> dict:
        """List filings matching optional filters, with cursor pagination.

        Args:
            kind: Filter by filing kind.
            status: Filter by status.
            period: Filter by period.
            limit: Maximum items to return.

        Returns:
            Filings, has_more, and next cursor.
        """
        if limit < 1:
            return self._err("invalid_limit", f"limit must be >= 1, got {limit}.", ["limit"])
        filings = [f for f in self.config.filings.values()]
        if kind:
            filings = [f for f in filings if f.kind == kind]
        if status:
            filings = [f for f in filings if f.status == status]
        if period:
            filings = [f for f in filings if f.period == period]
        filings = sorted(filings, key=lambda f: f.filing_id)
        sliced = filings[:limit]
        return {
            "filings": [f.model_dump() for f in sliced],
            "has_more": len(filings) > limit,
            "next_cursor": filings[limit].filing_id if len(filings) > limit else None,
        }

    # ------------------------------------------------------------------
    # Deadlines & compliance
    # ------------------------------------------------------------------

    def _deadline_rows(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: int = 30, include_overdue: bool = True,
                       scope_port: Optional[str] = None) -> List[dict]:
        """Compute derived deadline rows across ports, disputes, and filings."""
        rows = []
        today = self._today()
        holidays = set(self.config.provider.business_day_calendar)
        local_seq = 0

        def bdays(start: date, end: date) -> int:
            if end >= start:
                days = 0
                cur = start
                while cur < end:
                    cur += timedelta(days=1)
                    if cur.weekday() < 5 and cur.isoformat() not in holidays:
                        days += 1
                return days
            days = 0
            cur = end
            while cur < start:
                cur += timedelta(days=1)
                if cur.weekday() < 5 and cur.isoformat() not in holidays:
                    days += 1
            return -days

        def status_of(due_dt: str, met: bool) -> str:
            if met:
                return "met"
            due = date.fromisoformat(due_dt[:10])
            remaining = bdays(today, due)
            if remaining < 0:
                return "overdue"
            if remaining <= 3:
                return "due_soon"
            return "open"

        for pid, p in self.config.port_requests.items():
            if scope_port is not None and pid != scope_port:
                continue
            met = p.status in ("activated", "completed", "declined", "cancelled")
            kind_label = "port_due_complex" if p.scope == "complex" else "port_due_simple"
            local_seq += 1
            rows.append({
                "deadline_id": f"DL-{local_seq:04d}",
                "kind": kind_label,
                "subject_type": "PortRequest",
                "subject_id": pid,
                "basis_date": p.requested_at,
                "due_date": p.due_at,
                "business_days_remaining": bdays(today, date.fromisoformat(p.due_at[:10])),
                "status": status_of(p.due_at, met),
                "consequence": (f"Failure to complete the {p.scope} port within "
                                f"{'4' if p.scope=='complex' else '1'} business days triggers an "
                                "FCC noncompliance flag and escalates to the NPAC."),
            })
            if p.direction == "port_in" and not met and p.foc is None and p.declination is None:
                window = self.config.provider.policy_windows.losing_carrier_response_business_days
                resp_deadline = self._add_business_days(date.fromisoformat(p.requested_at[:10]), window)
                resp_due = f"{resp_deadline.isoformat()}T{p.requested_at[11:19]}Z"
                local_seq += 1
                rows.append({
                    "deadline_id": f"DL-{local_seq:04d}",
                    "kind": "losing_carrier_response",
                    "subject_type": "PortRequest",
                    "subject_id": pid,
                    "basis_date": p.requested_at,
                    "due_date": resp_due,
                    "business_days_remaining": bdays(today, resp_deadline),
                    "status": status_of(resp_due, False),
                    "consequence": "Failure to receive the losing carrier's FOC/declination in "
                                   "time escalates the port to the NPAC.",
                })
            if (p.direction == "port_in" and not met and p.verification is None
                    and self.config.provider.policy_windows.verification_required):
                local_seq += 1
                rows.append({
                    "deadline_id": f"DL-{local_seq:04d}",
                    "kind": "verification",
                    "subject_type": "PortRequest",
                    "subject_id": pid,
                    "basis_date": p.requested_at,
                    "due_date": p.due_at,
                    "business_days_remaining": bdays(today, date.fromisoformat(p.due_at[:10])),
                    "status": status_of(p.due_at, False),
                    "consequence": "Port-in cannot activate without verified customer authorization.",
                })
            if p.direction == "port_out" and not met and p.foc is None and p.declination is None:
                window = self.config.provider.policy_windows.losing_carrier_response_business_days
                resp_deadline = self._add_business_days(date.fromisoformat(p.requested_at[:10]), window)
                resp_due = f"{resp_deadline.isoformat()}T{p.requested_at[11:19]}Z"
                local_seq += 1
                rows.append({
                    "deadline_id": f"DL-{local_seq:04d}",
                    "kind": "losing_carrier_response",
                    "subject_type": "PortRequest",
                    "subject_id": pid,
                    "basis_date": p.requested_at,
                    "due_date": resp_due,
                    "business_days_remaining": bdays(today, resp_deadline),
                    "status": status_of(resp_due, False),
                    "consequence": "Failure to respond to the port-out in time draws an FCC complaint.",
                })

        for did, d in self.config.disputes.items():
            filed_date = date.fromisoformat(d.filed_at[:10])
            window = self.config.provider.policy_windows.dispute_filing_days
            resp_due = (filed_date + timedelta(days=window)).isoformat() + "T23:59:59Z"
            met = d.status == "resolved"
            local_seq += 1
            rows.append({
                "deadline_id": f"DL-{local_seq:04d}",
                "kind": "dispute_window",
                "subject_type": "PortDispute",
                "subject_id": did,
                "basis_date": d.filed_at,
                "due_date": resp_due,
                "business_days_remaining": bdays(today, date.fromisoformat(resp_due[:10])),
                "status": status_of(resp_due, met),
                "consequence": "Failure to resolve an erroneous-port dispute within the window "
                               "escalates the matter to the FCC.",
            })

        import calendar
        today_month = today.month
        current_year = today.year
        if today_month < 3:
            next_month, next_year = 3, current_year
        elif today_month < 9:
            next_month, next_year = 9, current_year
        else:
            next_month, next_year = 3, current_year + 1
        last_day = calendar.monthrange(next_year, next_month)[1]
        due_dt = f"{next_year}-{next_month:02d}-{last_day:02d}T23:59:59Z"
        local_seq += 1
        rows.append({
            "deadline_id": f"DL-{local_seq:04d}",
            "kind": "utilization_filing",
            "subject_type": "RegulatoryFiling",
            "subject_id": "PROV-SELF",
            "basis_date": today.isoformat() + "T00:00:00Z",
            "due_date": due_dt,
            "business_days_remaining": bdays(today, date.fromisoformat(due_dt[:10])),
            "status": status_of(due_dt, False),
            "consequence": "Failure to file the semi-annual FCC number-utilization report draws "
                           "a forfeiture and compliance review.",
        })

        if kind:
            rows = [r for r in rows if r["kind"] == kind]
        if subject_id:
            rows = [r for r in rows if r["subject_id"] == subject_id]
        if not include_overdue:
            rows = [r for r in rows if r["status"] != "overdue"]
        filtered = [r for r in rows if r["business_days_remaining"] <= horizon_days]
        filtered = sorted(filtered, key=lambda r: (r["business_days_remaining"], r["deadline_id"]))
        return filtered

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: int = 30, include_overdue: bool = True) -> dict:
        """The derived dated-obligation inventory across ports, disputes, and filings.

        Args:
            kind: Filter by deadline kind.
            subject_id: Filter by owning record ID.
            horizon_days: Include deadlines within this many days from today.
            include_overdue: Include overdue items.

        Returns:
            Derived Deadline rows.
        """
        rows = self._deadline_rows(kind=kind, subject_id=subject_id,
                                   horizon_days=horizon_days, include_overdue=include_overdue)
        return {"deadlines": rows}

    @tool
    def check_compliance(self, horizon_days: int = 30, port_request_id: Optional[str] = None) -> dict:
        """Audit sweep recomputing every clock and flagging violations with regulatory consequence.

        Args:
            horizon_days: Include obligations within this many days from today.
            port_request_id: Scope check to a single port.

        Returns:
            Violations, warnings, and open obligation count.
        """
        rows = self._deadline_rows(horizon_days=horizon_days, include_overdue=True,
                                   scope_port=port_request_id)
        violations = []
        warnings = []
        open_count = 0
        for r in rows:
            open_count += 1
            if r["status"] == "overdue":
                violations.append({
                    "deadline_id": r["deadline_id"],
                    "kind": r["kind"],
                    "subject_id": r["subject_id"],
                    "due_date": r["due_date"],
                    "business_days_remaining": r["business_days_remaining"],
                    "consequence": r["consequence"],
                })
            elif r["status"] == "due_soon":
                warnings.append({
                    "deadline_id": r["deadline_id"],
                    "kind": r["kind"],
                    "subject_id": r["subject_id"],
                    "due_date": r["due_date"],
                    "business_days_remaining": r["business_days_remaining"],
                    "consequence": r["consequence"],
                })
        return {"violations": violations, "warnings": warnings, "open_obligations": open_count}


TOOL_CLASS = TelecomNumberPortabilityDesk