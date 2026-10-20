
"""SecurityIncidentResponseDesk — SOC incident-response and privacy-breach notification desk."""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Reference vocabularies (closed sets)
# --------------------------------------------------------------------------- #

INCIDENT_STATUSES = ["triggered", "acknowledged", "resolved"]
INCIDENT_URGENCIES = ["high", "low"]
ALERT_SEVERITIES = ["critical", "error", "warning", "info"]
ALERT_STATUSES = ["triggered", "resolved"]
RESPONDER_ROLES = ["admin", "manager", "responder", "observer"]
SERVICE_STATUSES = ["active", "warning", "disabled"]
ALERT_CREATION_MODES = ["create_alerts_and_incidents", "create_alerts_only"]
COMPONENT_STATUSES = [
    "operational",
    "degraded_performance",
    "partial_outage",
    "major_outage",
    "under_maintenance",
]
PUBLIC_UPDATE_STATUSES = ["investigating", "identified", "monitoring", "verified", "resolved"]
UPDATE_STATUS_ORDER = {s: i for i, s in enumerate(PUBLIC_UPDATE_STATUSES)}
ASSET_TYPES = [
    "application",
    "database",
    "endpoint",
    "cloud_account",
    "saas_tenant",
    "file_share",
    "backup_media",
    "network_device",
    "email_tenant",
]
ASSET_ENVIRONMENTS = ["production", "staging", "corporate"]
ENCRYPTION_MODES = ["none", "aes_256", "kms_managed"]
DATA_CLASSIFICATIONS = [
    "public",
    "internal",
    "confidential",
    "restricted",
    "personal_data",
    "special_category_personal_data",
    "phi",
    "cardholder_data",
    "credentials_and_secrets",
    "source_code",
    "financial_records",
    "customer_contract_data",
]
INCIDENT_CATEGORIES = [
    "ransomware",
    "business_email_compromise",
    "phishing_credential_harvest",
    "credential_stuffing",
    "web_application_compromise",
    "data_exfiltration",
    "insider_misuse",
    "denial_of_service",
    "misconfiguration_exposure",
    "lost_or_stolen_device",
    "third_party_breach",
    "supply_chain_compromise",
    "malware_infection",
    "unauthorized_access",
    "physical_security_incident",
]
RESOLUTION_CODES = [
    "false_positive",
    "benign_activity",
    "duplicate",
    "operational_fix_applied",
    "workaround_applied",
    "change_related",
    "misconfiguration_remediated",
    "malware_eradicated",
    "contained_no_data_loss",
    "confirmed_breach_remediated",
    "vendor_patch_pending",
    "legal_hold_open",
    "inconclusive_no_further_action",
]
CRITICALITIES = ["tier_1", "tier_2", "tier_3"]
ACTION_PHASE_BY_TYPE = {
    "isolate_endpoint": "containment",
    "disable_account": "containment",
    "revoke_session_tokens": "containment",
    "revoke_api_key": "containment",
    "block_ip_or_domain": "containment",
    "quarantine_email": "containment",
    "disable_mailbox_forwarding": "containment",
    "enable_waf_rule": "containment",
    "force_password_reset": "eradication",
    "reset_mfa_enrollment": "eradication",
    "rotate_encryption_key": "eradication",
    "patch_vulnerability": "eradication",
    "take_service_offline": "eradication",
    "restore_from_backup": "recovery",
    "preserve_forensic_image": "recovery",
}
RESPONSE_ACTION_TYPES = sorted(ACTION_PHASE_BY_TYPE.keys())
ACTION_STATUSES = ["planned", "executed", "failed", "reverted"]
ACTION_PHASES = ["containment", "eradication", "recovery"]
LOG_ENTRY_TYPES = [
    "trigger_log_entry",
    "acknowledge_log_entry",
    "unacknowledge_log_entry",
    "resolve_log_entry",
    "assign_log_entry",
    "reassign_log_entry",
    "escalate_log_entry",
    "notify_log_entry",
    "annotate_log_entry",
]
LOG_CHANNELS = ["web", "api", "phone", "email", "sms", "slack"]
NOTIFICATION_RECIPIENT_TYPES = [
    "supervisory_authority",
    "affected_individual",
    "hhs_ocr",
    "state_attorney_general",
    "consumer_reporting_agency",
    "media_outlet",
    "card_network",
    "securities_regulator",
    "cisa_csirt",
    "law_enforcement",
    "cyber_insurer",
    "business_partner",
    "internal_executive_committee",
]
NOTIFICATION_METHODS = [
    "regulator_portal",
    "email",
    "written_letter",
    "web_form",
    "mass_mail",
    "phone",
]
NOTIFICATION_STATUSES = [
    "pending",
    "sent",
    "acknowledged",
    "information_requested",
]
PERMITTED_METHODS_BY_RECIPIENT = {
    "supervisory_authority": ["regulator_portal", "email", "written_letter", "web_form"],
    "affected_individual": ["email", "written_letter", "mass_mail", "phone"],
    "hhs_ocr": ["regulator_portal", "web_form", "written_letter"],
    "state_attorney_general": ["regulator_portal", "web_form", "email", "written_letter"],
    "consumer_reporting_agency": ["email", "web_form", "written_letter"],
    "media_outlet": ["email", "web_form", "written_letter"],
    "card_network": ["email", "phone", "written_letter"],
    "securities_regulator": ["regulator_portal", "web_form", "email"],
    "cisa_csirt": ["regulator_portal", "web_form", "email"],
    "law_enforcement": ["phone", "email", "web_form"],
    "cyber_insurer": ["email", "phone", "written_letter"],
    "business_partner": ["email", "written_letter"],
    "internal_executive_committee": ["email"],
}
ASSESSMENT_STATUSES = ["pending_notifications", "complete", "not_a_breach"]
DETERMINATIONS = [
    "not_a_breach",
    "reportable_dpa",
    "reportable_individuals",
    "reportable_both",
]
RISK_OF_HARM_LEVELS = ["none", "low", "medium", "high"]
OBLIGATION_STATUSES = ["pending", "notified"]
PIR_STATUSES = ["draft", "completed"]
ACTION_ITEM_STATUSES = ["open", "in_progress", "closed"]
CONTACT_METHOD_TYPES = [
    "email_contact_method",
    "phone_contact_method",
    "sms_contact_method",
    "push_notification_contact_method",
    "slack_contact_method",
    "whatsapp_contact_method",
]
ESCALATION_TARGET_TYPES = ["user_reference", "schedule_reference"]

TEAMS = [
    {"id": "PQ9K7I8", "type": "team_reference", "summary": "Security Operations Center"},
    {"id": "PQ9K7I9", "type": "team_reference", "summary": "Security Engineering"},
    {"id": "PQ9K7IA", "type": "team_reference", "summary": "Identity & Access Management"},
    {"id": "PQ9K7IB", "type": "team_reference", "summary": "Privacy Office"},
    {"id": "PQ9K7IC", "type": "team_reference", "summary": "Legal & Compliance"},
    {"id": "PQ9K7ID", "type": "team_reference", "summary": "IT Infrastructure"},
    {"id": "PQ9K7IE", "type": "team_reference", "summary": "Application Engineering"},
    {"id": "PQ9K7IF", "type": "team_reference", "summary": "Executive Leadership"},
]

INCIDENT_PRIORITIES = [
    {
        "id": "P1T1",
        "name": "P1 - Critical",
        "description": "Confirmed compromise or total outage of a tier-1 service.",
        "order": 1,
        "ack_target_minutes": 15,
    },
    {
        "id": "P2H2",
        "name": "P2 - High",
        "description": "Likely compromise or degraded tier-1 service.",
        "order": 2,
        "ack_target_minutes": 30,
    },
    {
        "id": "P3M3",
        "name": "P3 - Moderate",
        "description": "Limited-scope security event needing investigation.",
        "order": 3,
        "ack_target_minutes": 240,
    },
    {
        "id": "P4L4",
        "name": "P4 - Low",
        "description": "Low-impact event handled during business hours.",
        "order": 4,
        "ack_target_minutes": 1440,
    },
    {
        "id": "P5I5",
        "name": "P5 - Informational",
        "description": "Informational detection, no response required.",
        "order": 5,
        "ack_target_minutes": 4320,
    },
]

REGULATORY_CLOCK_CATALOG = [
    {
        "code": "gdpr_art33",
        "recipient_type": "supervisory_authority",
        "jurisdiction": "EU/EEA",
        "legal_basis": "GDPR Art. 33(1)",
        "clock": "72 h calendar hours from awareness",
    },
    {
        "code": "gdpr_art34",
        "recipient_type": "affected_individual",
        "jurisdiction": "EU/EEA",
        "legal_basis": "GDPR Art. 34(1)",
        "clock": "without undue delay (modelled 72 h)",
    },
    {
        "code": "nis2_early_warning",
        "recipient_type": "cisa_csirt",
        "jurisdiction": "EU/EEA",
        "legal_basis": "NIS2 (EU) 2022/2555 Art. 23(4)(a)",
        "clock": "24 h",
    },
    {
        "code": "nis2_incident_notification",
        "recipient_type": "cisa_csirt",
        "jurisdiction": "EU/EEA",
        "legal_basis": "NIS2 Art. 23(4)(b)",
        "clock": "72 h",
    },
    {
        "code": "nis2_final_report",
        "recipient_type": "cisa_csirt",
        "jurisdiction": "EU/EEA",
        "legal_basis": "NIS2 Art. 23(4)(d)",
        "clock": "1 month",
    },
    {
        "code": "hipaa_individual",
        "recipient_type": "affected_individual",
        "jurisdiction": "US (HIPAA)",
        "legal_basis": "45 CFR 164.404(b)",
        "clock": "<= 60 calendar days from discovery",
    },
    {
        "code": "hipaa_hhs_500plus",
        "recipient_type": "hhs_ocr",
        "jurisdiction": "US",
        "legal_basis": "45 CFR 164.408(b)",
        "clock": "contemporaneous with individual notice",
    },
    {
        "code": "hipaa_hhs_under500_annual",
        "recipient_type": "hhs_ocr",
        "jurisdiction": "US",
        "legal_basis": "45 CFR 164.408(c)",
        "clock": "annual log, by 1 March following",
    },
    {
        "code": "hipaa_media",
        "recipient_type": "media_outlet",
        "jurisdiction": "US state",
        "legal_basis": "45 CFR 164.406",
        "clock": "<= 60 days when >= 500 state residents",
    },
    {
        "code": "sec_8k_item105",
        "recipient_type": "securities_regulator",
        "jurisdiction": "US",
        "legal_basis": "Form 8-K Item 1.05, Rel. 33-11216 / 34-97989",
        "clock": "4 business days after materiality determination",
    },
    {
        "code": "circia_covered_incident",
        "recipient_type": "cisa_csirt",
        "jurisdiction": "US",
        "legal_basis": "6 U.S.C. 681b(b)(1)",
        "clock": "72 h",
    },
    {
        "code": "circia_ransom_payment",
        "recipient_type": "cisa_csirt",
        "jurisdiction": "US",
        "legal_basis": "6 U.S.C. 681b(b)(2)",
        "clock": "24 h after payment",
    },
    {
        "code": "ca_ag",
        "recipient_type": "state_attorney_general",
        "jurisdiction": "US-CA",
        "legal_basis": "Cal. Civ. Code 1798.82(f)",
        "clock": "without unreasonable delay (modelled 30 d); threshold > 500",
    },
    {
        "code": "ca_individual",
        "recipient_type": "affected_individual",
        "jurisdiction": "US-CA",
        "legal_basis": "Cal. Civ. Code 1798.82(a)",
        "clock": "without unreasonable delay (modelled 30 d)",
    },
    {
        "code": "ny_ag_dos",
        "recipient_type": "state_attorney_general",
        "jurisdiction": "US-NY",
        "legal_basis": "NY Gen. Bus. Law 899-aa(8)(a)",
        "clock": "without unreasonable delay (modelled 30 d); threshold > 5000",
    },
    {
        "code": "ma_ag_ocabr",
        "recipient_type": "state_attorney_general",
        "jurisdiction": "US-MA",
        "legal_basis": "M.G.L. c. 93H 3(b)",
        "clock": "without unreasonable delay (modelled 30 d)",
    },
    {
        "code": "il_ag",
        "recipient_type": "state_attorney_general",
        "jurisdiction": "US-IL",
        "legal_basis": "815 ILCS 530/10(a)",
        "clock": "without unreasonable delay (modelled 30 d); threshold > 500",
    },
    {
        "code": "tx_ag",
        "recipient_type": "state_attorney_general",
        "jurisdiction": "US-TX",
        "legal_basis": "Tex. Bus. & Com. Code 521.053(b)",
        "clock": "60 days",
    },
    {
        "code": "fl_ag",
        "recipient_type": "state_attorney_general",
        "jurisdiction": "US-FL",
        "legal_basis": "Fla. Stat. 501.171(3)-(4)",
        "clock": "30 days; threshold >= 500",
    },
    {
        "code": "co_ag",
        "recipient_type": "state_attorney_general",
        "jurisdiction": "US-CO",
        "legal_basis": "Colo. Rev. Stat. 6-1-716(2)(g)",
        "clock": "30 days; threshold >= 500",
    },
    {
        "code": "wa_ag",
        "recipient_type": "state_attorney_general",
        "jurisdiction": "US-WA",
        "legal_basis": "RCW 19.255.010(6)",
        "clock": "30 days; threshold >= 500",
    },
    {
        "code": "pci_network",
        "recipient_type": "card_network",
        "jurisdiction": "global",
        "legal_basis": "PCI DSS v4.0.1 Req. 12.10.1 + card-brand rules",
        "clock": "24 h to acquirer/network",
    },
    {
        "code": "cyber_insurer",
        "recipient_type": "cyber_insurer",
        "jurisdiction": "n/a",
        "legal_basis": "policy notification condition",
        "clock": "48 h",
    },
    {
        "code": "law_enforcement",
        "recipient_type": "law_enforcement",
        "jurisdiction": "n/a",
        "legal_basis": "desk policy for suspected computer crime",
        "clock": "24 h",
    },
]

ERROR_CODES = {
    "Invalid Input Provided": 2001,
    "Not Found": 2100,
}

HOLIDAYS_2026 = [
    {"date": "2026-01-01", "name": "New Year's Day"},
    {"date": "2026-01-19", "name": "Martin Luther King, Jr. Day"},
    {"date": "2026-02-16", "name": "Washington's Birthday"},
    {"date": "2026-05-25", "name": "Memorial Day"},
    {"date": "2026-06-19", "name": "Juneteenth National Independence Day"},
    {"date": "2026-07-03", "name": "Independence Day (observed)"},
    {"date": "2026-09-07", "name": "Labor Day"},
    {"date": "2026-10-12", "name": "Columbus Day"},
    {"date": "2026-11-11", "name": "Veterans Day"},
    {"date": "2026-11-26", "name": "Thanksgiving Day"},
    {"date": "2026-12-25", "name": "Christmas Day"},
]


# --------------------------------------------------------------------------- #
# Pydantic models
# --------------------------------------------------------------------------- #


class Holiday(BaseModel):
    """One non-working day in the shipped holiday calendar."""

    date: str = Field(default="2026-01-01", description="Calendar date (YYYY-MM-DD).")
    name: str = Field(default="Holiday", description="Holiday display name.")


class PrivacyOfficer(BaseModel):
    """The accountable DPO/CPO for regulator filings."""

    responder_id: str = Field(default="P4RTY7K", description="Responder id of the privacy officer.")
    name: str = Field(default="Dana Whitfield", description="Privacy officer name.")
    email: str = Field(default="dana.whitfield@northwindhealth.example", description="Privacy officer email.")
    title: str = Field(default="Chief Privacy Officer", description="Privacy officer title.")


class SupervisoryAuthority(BaseModel):
    """The GDPR Art. 4(21) lead supervisory authority."""

    name: str = Field(default="Data Protection Commission (Ireland)", description="Authority name.")
    country: str = Field(default="IE", description="Country code.")
    portal: str = Field(default="https://www.dataprotection.ie/report-a-breach", description="Filing portal URL.")


class CyberInsurance(BaseModel):
    """The cyber insurance policy whose notification window feeds an obligation clock."""

    carrier: str = Field(default="Ardent Specialty Insurance", description="Carrier name.")
    policy_number: str = Field(default="CYB-2026-004188", description="Policy number.")
    notification_window_hours: int = Field(default=48, ge=0, description="Hours allowed to notify the insurer.")
    hotline: str = Field(default="+1-800-555-0142", description="Claims hotline.")


class BusinessDayDefinitions(BaseModel):
    """Business-day windows used by the SEC and PIR clocks."""

    sec_materiality_disclosure: int = Field(default=4, ge=0, description="Business days after materiality determination.")
    post_incident_review: int = Field(default=5, ge=0, description="Business days after incident resolution.")


class DeskProfile(BaseModel):
    """Singleton desk configuration read by every clock and legal-entity decision."""

    desk_id: str = Field(default="NW-SOC-1", description="Desk identifier.")
    organization_name: str = Field(default="Northwind Health Systems, Inc.", description="Legal entity name.")
    soc_name: str = Field(default="Northwind Global Security Operations Center", description="Operating SOC name.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone for display and business-day maths.")
    today: str = Field(default="2026-03-02", description="Simulated clock date (YYYY-MM-DD).")
    current_time: str = Field(default="2026-03-02T14:00:00Z", description="Simulated clock instant (RFC 3339).")
    holiday_calendar: str = Field(default="US_FEDERAL_2026", description="Key into the shipped holiday table.")
    holidays: List[Holiday] = Field(
        default_factory=lambda: [Holiday(date=entry["date"], name=entry["name"]) for entry in HOLIDAYS_2026],
        description="Expanded holiday calendar.",
    )
    privacy_officer: PrivacyOfficer = Field(default_factory=PrivacyOfficer, description="Accountable privacy officer.")
    supervisory_authority: SupervisoryAuthority = Field(default_factory=SupervisoryAuthority, description="Lead supervisory authority.")
    sec_registrant: bool = Field(default=True, description="Gates the sec_8k_item105 obligation.")
    hipaa_covered_entity: bool = Field(default=True, description="Gates the HIPAA obligations.")
    circia_covered_entity: bool = Field(default=True, description="Gates the CIRCIA obligations.")
    pci_merchant_level: str = Field(default="Level 1", description="Merchant level driving the card-network path.")
    cyber_insurance: CyberInsurance = Field(default_factory=CyberInsurance, description="Cyber insurance policy.")
    business_day_definitions: BusinessDayDefinitions = Field(default_factory=BusinessDayDefinitions, description="Business-day windows.")


class TeamRef(BaseModel):
    """A team reference."""

    id: str = Field(default="PQ9K7I8", description="Team id.")
    type: str = Field(default="team_reference", description="Reference discriminator.")
    summary: str = Field(default="Security Operations Center", description="Team name.")


class ContactMethod(BaseModel):
    """A paging destination for a responder."""

    id: str = Field(default="P1A2B3C", description="Contact method id.")
    type: Literal[
        "email_contact_method",
        "phone_contact_method",
        "sms_contact_method",
        "push_notification_contact_method",
        "slack_contact_method",
        "whatsapp_contact_method",
    ] = Field(default="email_contact_method", description="Contact method type.")
    label: str = Field(default="Work", description="Display label.")
    address: str = Field(default="", description="Destination address (email, number, handle).")
    send_short_email: bool = Field(default=False, description="Whether short email alerts are delivered.")


class Responder(BaseModel):
    """A human on the SOC roster."""

    id: str = Field(default="PXPGF42", description="PagerDuty-style 7-char responder id.")
    type: str = Field(default="user", description="Constant 'user'.")
    name: str = Field(default="Earline Greenholt", description="Full name.")
    email: str = Field(default="earline.greenholt@northwindhealth.example", description="Unique work email.")
    role: Literal["admin", "manager", "responder", "observer"] = Field(default="responder", description="Roster role.")
    job_title: Optional[str] = Field(default=None, description="Desk job title.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone.")
    color: Optional[str] = Field(default=None, description="Hex avatar colour.")
    description: Optional[str] = Field(default=None, description="Free-text note.")
    active: bool = Field(default=True, description="Whether the responder can receive pages.")
    teams: List[TeamRef] = Field(default_factory=list, description="Team references.")
    contact_methods: List[ContactMethod] = Field(default_factory=list, description="Paging destinations.")
    certifications: List[str] = Field(default_factory=list, description="Held certifications.")


class Schedule(BaseModel):
    """A 24x7 or business-hours on-call rotation."""

    id: str = Field(default="PSCH01", description="Schedule id.")
    type: str = Field(default="schedule", description="Constant 'schedule'.")
    name: str = Field(default="SOC Tier 1 24x7", description="Schedule name.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone.")
    description: Optional[str] = Field(default=None, description="Schedule description.")
    user_ids: List[str] = Field(default_factory=list, description="Responders on the rotation.")


class ScheduleRef(BaseModel):
    """A schedule reference used in escalation rules and on-call rows."""

    id: str = Field(default="PSCH01", description="Schedule id.")
    type: str = Field(default="schedule_reference", description="Reference discriminator.")
    summary: str = Field(default="SOC Tier 1 24x7", description="Schedule name.")


class EscalationTarget(BaseModel):
    """One paging target inside an escalation rule."""

    id: str = Field(default="PSCH01", description="Target id (schedule or responder).")
    type: Literal["user_reference", "schedule_reference"] = Field(default="schedule_reference", description="Target type.")
    summary: str = Field(default="SOC Tier 1 24x7", description="Target name.")


class EscalationRule(BaseModel):
    """One ordered escalation rule with its delay and targets."""

    id: str = Field(default="ER-1", description="Rule id.")
    escalation_delay_in_minutes: int = Field(default=5, ge=0, description="Minutes before the level is overdue.")
    targets: List[EscalationTarget] = Field(default_factory=list, description="Paging targets for this level.")


class EscalationPolicy(BaseModel):
    """A policy resolving which responders are paged at each level."""

    id: str = Field(default="PQ9K7I8", description="Escalation policy id.")
    type: str = Field(default="escalation_policy", description="Constant 'escalation_policy'.")
    name: str = Field(default="SOC Tier 1 -> Tier 2 -> Security Leadership", description="Policy name.")
    num_loops: int = Field(default=1, ge=1, description="How many times the rules repeat.")
    escalation_rules: List[EscalationRule] = Field(default_factory=list, description="Ordered escalation rules.")


class EscalationPolicyRef(BaseModel):
    """An escalation policy reference."""

    id: str = Field(default="PQ9K7I8", description="Escalation policy id.")
    type: str = Field(default="escalation_policy_reference", description="Reference discriminator.")
    summary: str = Field(default="SOC Tier 1 -> Tier 2 -> Security Leadership", description="Policy name.")


class IncidentUrgencyRule(BaseModel):
    """The default urgency rule for new incidents on a service."""

    type: Literal["constant", "use_support_hours"] = Field(default="constant", description="Rule kind.")
    urgency: Literal["high", "low"] = Field(default="high", description="Urgency applied by the rule.")


class SupportHours(BaseModel):
    """Fixed daily support hours used by use_support_hours urgency rules."""

    type: str = Field(default="fixed_time_per_day", description="Support hours type.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone.")
    start_time: str = Field(default="08:00:00", description="Local start time.")
    end_time: str = Field(default="18:00:00", description="Local end time.")
    days_of_week: List[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5], description="ISO weekdays in scope.")


class IntegrationType(BaseModel):
    """A detection integration feeding a service."""

    id: str = Field(default="P9RQ2X1", description="Integration id.")
    type: str = Field(default="crowdstrike", description="Integration kind.")
    label: str = Field(default="CrowdStrike Falcon", description="Integration display label.")


class Service(BaseModel):
    """A monitored system that originates alerts and carries the timeout clocks."""

    id: str = Field(default="PIJ90N7", description="Service id.")
    type: str = Field(default="service", description="Constant 'service'.")
    name: str = Field(default="Financial Reporting Platform", description="Service name.")
    description: str = Field(default="", description="What the service does.")
    created_at: str = Field(default="2024-01-15T00:00:00Z", description="Creation timestamp (RFC 3339).")
    status: Literal["active", "warning", "disabled"] = Field(default="active", description="Service status.")
    teams: List[TeamRef] = Field(default_factory=list, description="Owning teams.")
    escalation_policy: EscalationPolicyRef = Field(default_factory=EscalationPolicyRef, description="Escalation policy reference.")
    business_service_id: str = Field(default="BS-ERP-01", description="Customer-visible capability backed.")
    acknowledgement_timeout: Optional[int] = Field(default=1800, ge=0, description="Seconds before an unacked incident is overdue; null disables.")
    auto_resolve_timeout: Optional[int] = Field(default=14400, ge=0, description="Seconds after the last triggered alert before auto-resolve is due.")
    alert_creation: Literal["create_alerts_and_incidents", "create_alerts_only"] = Field(default="create_alerts_and_incidents", description="Alert creation mode.")
    incident_urgency_rule: IncidentUrgencyRule = Field(default_factory=IncidentUrgencyRule, description="Default urgency rule.")
    support_hours: SupportHours = Field(default_factory=SupportHours, description="Support hours definition.")
    integration_types: List[IntegrationType] = Field(default_factory=list, description="Detections integrations.")
    last_incident_timestamp: Optional[str] = Field(default=None, description="Timestamp of the most recent incident.")


class BusinessService(BaseModel):
    """A customer-visible capability joining services and assets to a status-page component."""

    id: str = Field(default="BS-ERP-01", description="Business service id.")
    name: str = Field(default="Financial Reporting (customer-facing)", description="Internal capability name.")
    description: str = Field(default="", description="What the capability provides.")
    team_id: str = Field(default="PQ9K7I8", description="Owning team id.")
    point_of_contact_responder_id: str = Field(default="P7K9L2M", description="Accountable responder id.")
    criticality: Literal["tier_1", "tier_2", "tier_3"] = Field(default="tier_2", description="Capability criticality.")
    component_name: str = Field(default="Financial Reporting", description="Unique published status-page component label.")
    status: Literal[
        "operational",
        "degraded_performance",
        "partial_outage",
        "major_outage",
        "under_maintenance",
    ] = Field(default="operational", description="Published component status.")
    status_updated_at: Optional[str] = Field(default=None, description="When the component status last changed.")
    status_updated_by_incident_id: Optional[str] = Field(default=None, description="Incident behind the last status change.")
    service_ids: List[str] = Field(default_factory=list, description="Technical services backing the capability.")
    asset_ids: List[str] = Field(default_factory=list, description="Information assets backing the capability.")
    customer_facing: bool = Field(default=True, description="Whether the capability may be published.")
    subscriber_count: int = Field(default=0, ge=0, description="Subscribers notified by an update.")


class InformationAsset(BaseModel):
    """The data-scope record that makes breach assessment computable."""

    id: str = Field(default="AST-1042", description="Asset id.")
    name: str = Field(default="FIN-DB-02 Reporting Database", description="Asset name.")
    type: Literal[
        "application",
        "database",
        "endpoint",
        "cloud_account",
        "saas_tenant",
        "file_share",
        "backup_media",
        "network_device",
        "email_tenant",
    ] = Field(default="database", description="Asset type.")
    business_service_id: str = Field(default="BS-ERP-01", description="Capability the asset backs.")
    owner_responder_id: str = Field(default="P7K9L2M", description="Accountable responder id.")
    environment: Literal["production", "staging", "corporate"] = Field(default="production", description="Asset environment.")
    data_classifications: List[
        Literal[
            "public",
            "internal",
            "confidential",
            "restricted",
            "personal_data",
            "special_category_personal_data",
            "phi",
            "cardholder_data",
            "credentials_and_secrets",
            "source_code",
            "financial_records",
            "customer_contract_data",
        ]
    ] = Field(default_factory=list, description="Data classes present on the asset.")
    records_count: int = Field(default=0, ge=0, description="Number of records held.")
    contains_personal_data: bool = Field(default=False, description="Whether personal data is present.")
    contains_phi: bool = Field(default=False, description="Whether PHI is present.")
    contains_cardholder_data: bool = Field(default=False, description="Whether cardholder data is present.")
    individual_count_by_jurisdiction: Dict[str, int] = Field(default_factory=dict, description="Jurisdiction code -> affected resident count.")
    encryption_at_rest: Literal["none", "aes_256", "kms_managed"] = Field(default="none", description="Encryption at rest mode.")
    encryption_keys_compromised: bool = Field(default=False, description="Whether the at-rest keys were compromised.")
    last_assessed_at: Optional[str] = Field(default=None, description="When the asset was last assessed.")


class AlertCefDetails(BaseModel):
    """CEF-style alert metadata."""

    source_identity: str = Field(default="CrowdStrike Falcon", description="Source identity.")
    device_event_class_id: str = Field(default="Ransomware", description="Device event class id.")
    event_class: str = Field(default="Detection", description="Event class.")
    name: str = Field(default="LockBit encryption", description="Event name.")
    severity: str = Field(default="critical", description="Event severity.")


class AlertBody(BaseModel):
    """The PagerDuty alert body contract."""

    type: str = Field(default="alert_body", description="Constant 'alert_body'.")
    cef_details: AlertCefDetails = Field(default_factory=AlertCefDetails, description="CEF metadata.")
    details: Dict[str, str] = Field(default_factory=dict, description="Additional alert details.")


class Alert(BaseModel):
    """One inbound detection event."""

    id: str = Field(default="P5IPN6U", description="Alert id.")
    type: str = Field(default="alert", description="Constant 'alert'.")
    created_at: str = Field(default="2026-03-02T13:35:00Z", description="Detection timestamp (RFC 3339).")
    resolved_at: Optional[str] = Field(default=None, description="Resolution timestamp.")
    status: Literal["triggered", "resolved"] = Field(default="triggered", description="Alert status.")
    alert_key: str = Field(default="falcon:detect:000000000000", description="Deduplication key.")
    severity: Literal["critical", "error", "warning", "info"] = Field(default="critical", description="Alert severity.")
    service_id: str = Field(default="PIJ90N7", description="Service that emitted the alert.")
    incident_id: Optional[str] = Field(default=None, description="Incident the alert was grouped into.")
    source_integration: str = Field(default="CrowdStrike Falcon", description="Originating integration label.")
    summary: str = Field(default="Detection", description="One-line alert title.")
    body: AlertBody = Field(default_factory=AlertBody, description="Alert body.")


class IncidentBody(BaseModel):
    """The incident narrative body."""

    type: str = Field(default="incident_body", description="Constant 'incident_body'.")
    details: str = Field(default="", description="Incident narrative.")


class PriorityRef(BaseModel):
    """A priority reference."""

    id: str = Field(default="P3M3", description="Priority id.")
    type: str = Field(default="priority_reference", description="Reference discriminator.")
    summary: str = Field(default="P3 - Moderate", description="Priority display name.")


class UserRef(BaseModel):
    """A responder reference used as actor or assignee."""

    id: str = Field(default="PXPGF42", description="Responder id.")
    type: str = Field(default="user_reference", description="Reference discriminator.")
    summary: str = Field(default="Responder", description="Responder name.")


class ServiceRef(BaseModel):
    """A service reference."""

    id: str = Field(default="PIJ90N7", description="Service id.")
    type: str = Field(default="service_reference", description="Reference discriminator.")
    summary: str = Field(default="Service", description="Service name.")


class BusinessServiceRef(BaseModel):
    """A business service reference."""

    id: str = Field(default="BS-ERP-01", description="Business service id.")
    type: str = Field(default="business_service_reference", description="Reference discriminator.")
    summary: str = Field(default="Capability", description="Business service name.")


class Assignment(BaseModel):
    """One assignment event on an incident."""

    at: str = Field(default="2026-03-02T13:35:00Z", description="When the assignment occurred.")
    assignee: UserRef = Field(default_factory=UserRef, description="Assigned responder.")


class Acknowledgement(BaseModel):
    """One acknowledgement event on an incident."""

    at: str = Field(default="2026-03-02T13:40:00Z", description="When the acknowledgement occurred.")
    acknowledger: UserRef = Field(default_factory=UserRef, description="Acknowledging responder.")


class AlertCounts(BaseModel):
    """Counts of alerts attached to an incident."""

    all: int = Field(default=0, ge=0, description="All attached alerts.")
    triggered: int = Field(default=0, ge=0, description="Attached alerts still triggered.")
    resolved: int = Field(default=0, ge=0, description="Attached alerts resolved.")


class Incident(BaseModel):
    """The aggregate root and central state machine."""

    id: str = Field(default="Q02JTS7", description="Incident id.")
    incident_number: int = Field(default=4400, ge=0, description="Monotonic incident number.")
    type: str = Field(default="incident", description="Constant 'incident'.")
    title: str = Field(default="Incident", description="Short incident title.")
    body: IncidentBody = Field(default_factory=IncidentBody, description="Incident narrative.")
    status: Literal["triggered", "acknowledged", "resolved"] = Field(default="triggered", description="Incident status.")
    urgency: Literal["high", "low"] = Field(default="high", description="Incident urgency.")
    priority: PriorityRef = Field(default_factory=PriorityRef, description="Priority reference.")
    incident_category: str = Field(default="unauthorized_access", description="Incident category from the reference table.")
    security_incident: bool = Field(default=True, description="Whether this is a security incident.")
    incident_key: Optional[str] = Field(default=None, description="Idempotency key.")
    created_at: str = Field(default="2026-03-02T13:35:00Z", description="Declaration timestamp.")
    updated_at: str = Field(default="2026-03-02T13:35:00Z", description="Last modification timestamp.")
    resolved_at: Optional[str] = Field(default=None, description="Resolution timestamp.")
    last_status_change_at: str = Field(default="2026-03-02T13:35:00Z", description="When status or level last changed.")
    last_status_change_by: UserRef = Field(default_factory=UserRef, description="Actor of the last change.")
    service_id: str = Field(default="PIJ90N7", description="Service carrying the incident.")
    business_service_id: str = Field(default="BS-ERP-01", description="Affected capability.")
    escalation_policy: EscalationPolicyRef = Field(default_factory=EscalationPolicyRef, description="Escalation policy reference.")
    teams: List[TeamRef] = Field(default_factory=list, description="Team references.")
    escalation_level: int = Field(default=1, ge=1, description="Current escalation rule index.")
    assignments: List[Assignment] = Field(default_factory=list, description="Assignment history.")
    acknowledgements: List[Acknowledgement] = Field(default_factory=list, description="Acknowledgement history.")
    alert_counts: AlertCounts = Field(default_factory=AlertCounts, description="Attached alert counts.")
    is_mergeable: bool = Field(default=True, description="Mergeability flag.")
    resolution_code: Optional[str] = Field(default=None, description="Resolution code once resolved.")
    resolution_notes: Optional[str] = Field(default=None, description="Resolution notes.")
    detection_source: Optional[str] = Field(default=None, description="Named detection source.")


class IncidentLogEntry(BaseModel):
    """Append-only evidence of an incident lifecycle transition."""

    id: str = Field(default="R4TG1Y8", description="Log entry id.")
    type: Literal[
        "trigger_log_entry",
        "acknowledge_log_entry",
        "unacknowledge_log_entry",
        "resolve_log_entry",
        "assign_log_entry",
        "reassign_log_entry",
        "escalate_log_entry",
        "notify_log_entry",
        "annotate_log_entry",
    ] = Field(default="annotate_log_entry", description="Log entry type.")
    created_at: str = Field(default="2026-03-02T13:35:00Z", description="Transition timestamp.")
    incident_id: str = Field(default="Q02JTS7", description="Incident the entry belongs to.")
    agent: UserRef = Field(default_factory=UserRef, description="Acting responder or integration.")
    channel: Literal["web", "api", "phone", "email", "sms", "slack"] = Field(default="api", description="Channel of the change.")
    note: Optional[str] = Field(default=None, description="Free text for annotate and escalate entries.")
    previous_status: Optional[str] = Field(default=None, description="Status before the transition.")
    new_status: Optional[str] = Field(default=None, description="Status after the transition.")
    escalation_level: Optional[int] = Field(default=None, description="Escalation level recorded.")
    assignee_id: Optional[str] = Field(default=None, description="Assignee recorded.")
    alert_id: Optional[str] = Field(default=None, description="Alert that caused the entry.")


class ResponseAction(BaseModel):
    """A containment, eradication or recovery action."""

    id: str = Field(default="RA-2026-0088", description="Action id.")
    incident_id: str = Field(default="Q02JTS7", description="Incident the action belongs to.")
    asset_id: Optional[str] = Field(default=None, description="Information asset acted on.")
    target: str = Field(default="FIN-DB-02", description="Hostname, IP, domain, account UPN or mailbox.")
    action_type: str = Field(default="isolate_endpoint", description="Action type from the reference table.")
    phase: Literal["containment", "eradication", "recovery"] = Field(default="containment", description="Response phase.")
    status: Literal["planned", "executed", "failed", "reverted"] = Field(default="executed", description="Action status.")
    requested_by_responder_id: Optional[str] = Field(default=None, description="Responder who requested the action.")
    executed_by: Optional[str] = Field(default=None, description="Responder or automation that executed it.")
    executed_at: Optional[str] = Field(default=None, description="Execution timestamp.")
    reverted_at: Optional[str] = Field(default=None, description="Revert timestamp.")
    revert_reason: Optional[str] = Field(default=None, description="Why the action was reverted.")
    notes: Optional[str] = Field(default=None, description="Operator notes.")
    automation_runbook: Optional[str] = Field(default=None, description="Runbook or SOAR ticket reference.")


class AffectedComponent(BaseModel):
    """A component status transition applied by an incident update."""

    component_name: str = Field(default="Financial Reporting", description="Published component label.")
    old_status: str = Field(default="operational", description="Status before the update.")
    new_status: str = Field(default="degraded_performance", description="Status after the update.")


class IncidentUpdate(BaseModel):
    """A customer-facing status-page update."""

    id: str = Field(default="upd0000000001", description="Update id.")
    incident_id: str = Field(default="Q02JTS7", description="Incident described.")
    status: Literal["investigating", "identified", "monitoring", "verified", "resolved"] = Field(default="investigating", description="Public update status.")
    body: str = Field(default="We are investigating.", description="Customer-facing narrative.")
    created_at: str = Field(default="2026-03-02T14:05:00Z", description="Creation timestamp.")
    display_at: Optional[str] = Field(default=None, description="Back/post-dated publication time.")
    deliver_notifications: bool = Field(default=True, description="Whether subscribers were notified.")
    notified_subscriber_count: int = Field(default=0, ge=0, description="Subscribers notified.")
    affected_components: List[AffectedComponent] = Field(default_factory=list, description="Component transitions applied.")


class Obligation(BaseModel):
    """One computed regulatory or policy filing obligation."""

    obligation_id: str = Field(default="OB-1", description="Obligation id within the assessment.")
    code: str = Field(default="gdpr_art33", description="Obligation code from the clock catalog.")
    recipient_type: str = Field(default="supervisory_authority", description="Recipient type.")
    recipient_name: str = Field(default="Recipient", description="Named recipient.")
    jurisdiction: Optional[str] = Field(default=None, description="Jurisdiction code.")
    legal_basis: str = Field(default="", description="Statutory citation.")
    clock_description: str = Field(default="", description="Human description of the clock.")
    due_at: str = Field(default="2026-03-05T13:35:00Z", description="Computed due time.")
    threshold_applied: Optional[str] = Field(default=None, description="Threshold that triggered the obligation.")
    status: Literal["pending", "notified"] = Field(default="pending", description="Obligation status.")
    notification_id: Optional[str] = Field(default=None, description="Linked privacy notification id.")


class BreachAssessment(BaseModel):
    """The versioned privacy determination for one incident."""

    id: str = Field(default="BA-2026-0001", description="Assessment id.")
    incident_id: str = Field(default="Q02JTS7", description="Incident assessed.")
    version: int = Field(default=1, ge=1, description="Version number.")
    created_at: str = Field(default="2026-03-02T14:20:00Z", description="Creation timestamp.")
    assessed_by_responder_id: Optional[str] = Field(default=None, description="Responder who ran the assessment.")
    status: Literal["pending_notifications", "complete", "not_a_breach"] = Field(default="not_a_breach", description="Assessment status.")
    determination: Literal["not_a_breach", "reportable_dpa", "reportable_individuals", "reportable_both"] = Field(default="not_a_breach", description="Determination.")
    asset_ids: List[str] = Field(default_factory=list, description="In-scope information assets.")
    data_categories: List[str] = Field(default_factory=list, description="Data classes in scope.")
    affected_individual_count: int = Field(default=0, ge=0, description="Total individuals affected.")
    individual_count_by_jurisdiction: Dict[str, int] = Field(default_factory=dict, description="Jurisdiction code -> affected resident count.")
    risk_of_harm: Literal["none", "low", "medium", "high"] = Field(default="low", description="Risk of harm / probability of compromise.")
    unauthorized_access_confirmed: bool = Field(default=False, description="Gates the CIRCIA covered-incident obligation.")
    encryption_at_rest_applied: bool = Field(default=False, description="Safe-harbour input.")
    encryption_keys_compromised: bool = Field(default=False, description="Safe-harbour input.")
    ransom_paid: bool = Field(default=False, description="Gates the CIRCIA ransom-payment obligation.")
    ransom_paid_at: Optional[str] = Field(default=None, description="Payment time starting the 24-hour clock.")
    materiality_determined: bool = Field(default=False, description="Gates the SEC 8-K obligation.")
    materiality_determined_at: Optional[str] = Field(default=None, description="Time starting the 4-business-day SEC clock.")
    jurisdictions: List[str] = Field(default_factory=list, description="Union of explicit and derived jurisdictions.")
    obligations: List[Obligation] = Field(default_factory=list, description="Computed obligation ledger.")
    notes: Optional[str] = Field(default=None, description="Assessor narrative.")


class PrivacyNotification(BaseModel):
    """One filing obligation realisation."""

    id: str = Field(default="PN-2026-0001", description="Notification id.")
    breach_assessment_id: str = Field(default="BA-2026-0001", description="Assessment that emitted the obligation.")
    incident_id: str = Field(default="Q02JTS7", description="Incident notified.")
    obligation_id: str = Field(default="OB-1", description="Obligation realised.")
    recipient_type: str = Field(default="supervisory_authority", description="Recipient type.")
    recipient_name: str = Field(default="Recipient", description="Named recipient.")
    jurisdiction: Optional[str] = Field(default=None, description="Jurisdiction code.")
    legal_basis: str = Field(default="", description="Statutory citation.")
    due_at: str = Field(default="2026-03-05T13:35:00Z", description="Statutory due time.")
    clock_description: str = Field(default="", description="Human description of the clock.")
    status: Literal["pending", "sent", "acknowledged", "information_requested"] = Field(default="sent", description="Notification status.")
    sent_at: Optional[str] = Field(default=None, description="Submission time.")
    acknowledged_at: Optional[str] = Field(default=None, description="Acknowledgement time.")
    late: bool = Field(default=False, description="Whether the filing was late.")
    late_by_seconds: int = Field(default=0, ge=0, description="Seconds past due at submission.")
    method: Literal[
        "regulator_portal",
        "email",
        "written_letter",
        "web_form",
        "mass_mail",
        "phone",
    ] = Field(default="email", description="Filing method.")
    reference_number: Optional[str] = Field(default=None, description="Recipient reference or claim id.")
    summary: str = Field(default="", description="Notification narrative.")
    follow_up_due_at: Optional[str] = Field(default=None, description="Due time for a follow-up information request.")
    response_notes: Optional[str] = Field(default=None, description="Notes on a follow-up reply.")


class ActionItem(BaseModel):
    """A dated corrective action from a post-incident review."""

    id: str = Field(default="CA-2026-0001", description="Corrective action id.")
    description: str = Field(default="Corrective action", description="What must be done.")
    owner_responder_id: str = Field(default="P7K9L2M", description="Accountable responder.")
    due_date: str = Field(default="2026-03-20", description="Due date (YYYY-MM-DD).")
    status: Literal["open", "in_progress", "closed"] = Field(default="open", description="Action status.")
    closed_at: Optional[str] = Field(default=None, description="Closure timestamp.")


class PostIncidentReview(BaseModel):
    """The post-incident activity record closing an incident out."""

    id: str = Field(default="PIR-2026-0001", description="Review id.")
    incident_id: str = Field(default="Q02JTS7", description="Resolved incident under review.")
    status: Literal["draft", "completed"] = Field(default="draft", description="Review status.")
    created_at: str = Field(default="2026-03-02T16:30:00Z", description="Creation timestamp.")
    scheduled_for: Optional[str] = Field(default=None, description="Planned review meeting time.")
    completed_at: Optional[str] = Field(default=None, description="Completion timestamp.")
    facilitator_responder_id: Optional[str] = Field(default=None, description="Facilitating responder.")
    due_at: str = Field(default="2026-03-09T16:00:00Z", description="Computed due time.")
    root_cause: Optional[str] = Field(default=None, description="Root cause narrative.")
    contributing_factors: List[str] = Field(default_factory=list, description="Contributing factors.")
    lessons_learned: Optional[str] = Field(default=None, description="Lessons learned narrative.")
    action_items: List[ActionItem] = Field(default_factory=list, description="Corrective actions.")


SCHEDULE_NAMES = {
    "PSCH01": "SOC Tier 1 24x7",
    "PSCH02": "SOC Tier 2 24x7",
    "PSCH03": "Security Engineering follow-the-sun",
    "PSCH04": "Privacy Office business hours",
    "PSCH05": "Incident Commander rotation",
}

POLICY_NAMES = {
    "PQ9K7I8": "SOC Tier 1 -> Tier 2 -> Security Leadership",
    "PQ9K7I9": "Security Engineering -> SOC Escalation",
    "PQ9K7IA": "Privacy Office business hours",
}

_RESPONDER_SEED = [
    ("P4ADM1N", "Sam Okonkwo", "admin", "SOC Incident Commander", "America/New_York", "PQ9K7I8", ["GIAC GCIH", "GIAC GCIA"], "+1-202-555-0101"),
    ("PXPGF42", "Earline Greenholt", "responder", "SOC Tier 2 Analyst", "America/New_York", "PQ9K7I8", ["GIAC GCIH", "GCFA"], "+1-202-555-0102"),
    ("P7K9L2M", "Marcus Oyelaran", "manager", "SOC Tier 2 Lead", "America/New_York", "PQ9K7I8", ["GIAC GCIA", "GREM"], "+1-202-555-0103"),
    ("P3MN8Q4", "Priya Raghunathan", "responder", "Identity & Access Analyst", "America/Chicago", "PQ9K7IA", ["Okta Certified Professional"], "+1-202-555-0104"),
    ("PAANL07", "Grace Odum", "responder", "SOC Tier 1 Analyst", "America/New_York", "PQ9K7I8", ["CompTIA Security+"], "+1-202-555-0105"),
    ("P5SEC02", "Lena Fischer", "responder", "Security Engineer", "Europe/Berlin", "PQ9K7I9", ["GIAC GPEN"], "+49-30-5550-0106"),
    ("PBENG08", "Yusuf Karim", "responder", "Detection Engineer", "Europe/London", "PQ9K7I9", ["GIAC GCDA"], "+44-20-5550-0107"),
    ("P7IT004", "Tomas Novak", "responder", "Infrastructure Engineer", "Europe/Prague", "PQ9K7ID", ["AWS Solutions Architect"], "+420-2-5550-0108"),
    ("P8APP05", "Hee-Jin Park", "responder", "Application Engineer", "America/Los_Angeles", "PQ9K7IE", ["CISSP"], "+1-202-555-0109"),
    ("P4RTY7K", "Dana Whitfield", "manager", "Chief Privacy Officer", "America/New_York", "PQ9K7IB", ["CIPP/US", "CIPM"], "+1-202-555-0110"),
    ("P6LEG03", "Amara Diallo", "manager", "Deputy General Counsel", "America/New_York", "PQ9K7IC", ["Juris Doctor"], "+1-202-555-0111"),
    ("P9EXE06", "Roland Meyer", "observer", "Chief Information Security Officer", "America/New_York", "PQ9K7IF", ["CISSP", "CISM"], "+1-202-555-0112"),
]


def _team_ref(team_id: str) -> TeamRef:
    """Build a team reference from the shipped team table."""
    for team in TEAMS:
        if team["id"] == team_id:
            return TeamRef(id=team["id"], type="team_reference", summary=team["summary"])
    raise ValueError(f"unknown team id '{team_id}'")


def _policy_ref(policy_id: str) -> EscalationPolicyRef:
    """Build an escalation policy reference from the shipped policy table."""
    return EscalationPolicyRef(id=policy_id, type="escalation_policy_reference", summary=POLICY_NAMES[policy_id])


def _seed_responders() -> Dict[str, Responder]:
    """Build the shipped SOC roster."""
    result: Dict[str, Responder] = {}
    for index, row in enumerate(_RESPONDER_SEED, start=1):
        responder_id, name, role, title, tz, team_id, certs, phone = row
        email = name.lower().replace(" ", ".").replace("-", "") + "@northwindhealth.example"
        result[responder_id] = Responder(
            id=responder_id,
            name=name,
            email=email,
            role=role,
            job_title=title,
            time_zone=tz,
            color="#2E75B6",
            description=f"{title} on the Northwind SOC roster.",
            active=True,
            teams=[_team_ref(team_id)],
            contact_methods=[
                ContactMethod(id=f"PC{index:02d}A", type="email_contact_method", label="Work", address=email),
                ContactMethod(id=f"PC{index:02d}B", type="phone_contact_method", label="Mobile", address=phone),
                ContactMethod(id=f"PC{index:02d}C", type="slack_contact_method", label="Slack DM", address="@" + name.split()[0].lower()),
            ],
            certifications=list(certs),
        )
    return result


def _seed_schedules() -> Dict[str, Schedule]:
    """Build the shipped on-call schedules."""
    rotations = [
        ("PSCH01", ["PAANL07", "PXPGF42", "P3MN8Q4"]),
        ("PSCH02", ["P7K9L2M", "P8APP05"]),
        ("PSCH03", ["P5SEC02", "PBENG08", "P7IT004"]),
        ("PSCH04", ["P4RTY7K", "P6LEG03"]),
        ("PSCH05", ["P4ADM1N", "P9EXE06"]),
    ]
    result: Dict[str, Schedule] = {}
    for schedule_id, users in rotations:
        schedule = Schedule(
            id=schedule_id,
            name=SCHEDULE_NAMES[schedule_id],
            time_zone="America/New_York",
            description=f"Rotation for {SCHEDULE_NAMES[schedule_id]}.",
            user_ids=list(users),
        )
        result[schedule_id] = schedule
    return result


def _seed_escalation_policies() -> Dict[str, EscalationPolicy]:
    """Build the shipped escalation policies."""
    policies = [
        ("PQ9K7I8", [("ER-1", 5, "PSCH01"), ("ER-2", 15, "PSCH02"), ("ER-3", 30, "PSCH05")]),
        ("PQ9K7I9", [("ER-1", 10, "PSCH03"), ("ER-2", 20, "PSCH01")]),
        ("PQ9K7IA", [("ER-1", 30, "PSCH04"), ("ER-2", 60, "PSCH05")]),
    ]
    result: Dict[str, EscalationPolicy] = {}
    for policy_id, rule_rows in policies:
        rules = []
        for rule_id, delay, target_id in rule_rows:
            rules.append(
                EscalationRule(
                    id=rule_id,
                    escalation_delay_in_minutes=delay,
                    targets=[
                        EscalationTarget(
                            id=target_id,
                            type="schedule_reference",
                            summary=SCHEDULE_NAMES[target_id],
                        )
                    ],
                )
            )
        policy = EscalationPolicy(
            id=policy_id,
            name=POLICY_NAMES[policy_id],
            num_loops=1,
            escalation_rules=rules,
        )
        result[policy_id] = policy
    return result


_SERVICE_SEED = [
    {
        "id": "PIJ90N1",
        "name": "Okta Authentication",
        "description": "Workforce and customer identity provider.",
        "team_id": "PQ9K7IA",
        "business_service_id": "BS-IAM-01",
        "policy_id": "PQ9K7I8",
        "ack": 1800,
        "auto": 14400,
        "urgency": "high",
        "integrations": [("P9OKTA01", "okta", "Okta"), ("P9FALC01", "crowdstrike", "CrowdStrike Falcon")],
    },
    {
        "id": "PIJ90N7",
        "name": "Financial Reporting Platform",
        "description": "Month-end and regulatory reporting for the finance function.",
        "team_id": "PQ9K7IE",
        "business_service_id": "BS-ERP-01",
        "policy_id": "PQ9K7I8",
        "ack": 900,
        "auto": 14400,
        "urgency": "high",
        "integrations": [("P9FALC01", "crowdstrike", "CrowdStrike Falcon"), ("P9SPLK01", "splunk_es", "Splunk Enterprise Security")],
    },
    {
        "id": "PIJ90N2",
        "name": "Patient Portal API",
        "description": "Public API and portal serving patients and their families.",
        "team_id": "PQ9K7IE",
        "business_service_id": "BS-PAT-01",
        "policy_id": "PQ9K7I9",
        "ack": 900,
        "auto": 7200,
        "urgency": "high",
        "integrations": [("P9ZSCL01", "zscaler", "Zscaler Internet Access")],
    },
    {
        "id": "PIJ90N3",
        "name": "Corporate Email",
        "description": "Microsoft 365 corporate mail tenant.",
        "team_id": "PQ9K7ID",
        "business_service_id": "BS-EMAIL-01",
        "policy_id": "PQ9K7I8",
        "ack": 1800,
        "auto": 14400,
        "urgency": "high",
        "integrations": [("P9MDEF01", "microsoft_defender", "Microsoft Defender")],
    },
    {
        "id": "PIJ90N4",
        "name": "AWS Production Account",
        "description": "Production AWS organisation hosting clinical and finance workloads.",
        "team_id": "PQ9K7I9",
        "business_service_id": "BS-CLOUD-01",
        "policy_id": "PQ9K7I9",
        "ack": 600,
        "auto": 10800,
        "urgency": "high",
        "integrations": [("P9GRDD01", "aws_guardduty", "AWS GuardDuty")],
    },
    {
        "id": "PIJ90N5",
        "name": "Endpoint Fleet",
        "description": "Managed Windows and macOS endpoints across the enterprise.",
        "team_id": "PQ9K7I9",
        "business_service_id": "BS-ENDPOINT-01",
        "policy_id": "PQ9K7I8",
        "ack": 1800,
        "auto": 14400,
        "urgency": "high",
        "integrations": [("P9FALC01", "crowdstrike", "CrowdStrike Falcon")],
    },
    {
        "id": "PIJ90N6",
        "name": "Data Warehouse",
        "description": "Analytics and population-health data warehouse.",
        "team_id": "PQ9K7I9",
        "business_service_id": "BS-DW-01",
        "policy_id": "PQ9K7I9",
        "ack": 1800,
        "auto": 21600,
        "urgency": "low",
        "integrations": [("P9SPLK01", "splunk_es", "Splunk Enterprise Security")],
    },
    {
        "id": "PIJ90N8",
        "name": "VPN Gateway",
        "description": "Remote-access VPN concentrator pair.",
        "team_id": "PQ9K7ID",
        "business_service_id": "BS-CLOUD-01",
        "policy_id": "PQ9K7I9",
        "ack": 1800,
        "auto": 14400,
        "urgency": "high",
        "integrations": [("P9ZSCL01", "zscaler", "Zscaler Internet Access")],
    },
    {
        "id": "PIJ90N9",
        "name": "Public Website",
        "description": "Public marketing and patient-information website.",
        "team_id": "PQ9K7IE",
        "business_service_id": "BS-WEB-01",
        "policy_id": "PQ9K7I8",
        "ack": 1800,
        "auto": 14400,
        "urgency": "low",
        "integrations": [("P9ZSCL01", "zscaler", "Zscaler Internet Access")],
    },
]


def _seed_services() -> Dict[str, Service]:
    """Build the shipped monitored services."""
    result: Dict[str, Service] = {}
    for row in _SERVICE_SEED:
        service = Service(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            created_at="2024-01-15T00:00:00Z",
            status="active",
            teams=[_team_ref(row["team_id"])],
            escalation_policy=_policy_ref(row["policy_id"]),
            business_service_id=row["business_service_id"],
            acknowledgement_timeout=row["ack"],
            auto_resolve_timeout=row["auto"],
            alert_creation="create_alerts_and_incidents",
            incident_urgency_rule=IncidentUrgencyRule(type="constant", urgency=row["urgency"]),
            support_hours=SupportHours(),
            integration_types=[
                IntegrationType(id=iid, type=itype, label=label) for iid, itype, label in row["integrations"]
            ],
            last_incident_timestamp=None,
        )
        result[service.id] = service
    return result


_BUSINESS_SERVICE_SEED = [
    ("BS-ERP-01", "Financial Reporting (customer-facing)", "Financial Reporting", "Month-end reporting and regulatory filings for finance users.", "PQ9K7IE", "P8APP05", "tier_1", 3184, ["PIJ90N7"], ["AST-1042", "AST-1043"]),
    ("BS-IAM-01", "Workforce Sign-In", "Workforce Sign-In", "Single sign-on for workforce applications.", "PQ9K7IA", "P3MN8Q4", "tier_1", 2450, ["PIJ90N1"], ["AST-1044", "AST-1045"]),
    ("BS-PAT-01", "Patient Portal", "Patient Portal", "Patient-facing portal, appointment booking and results.", "PQ9K7IE", "P8APP05", "tier_1", 8900, ["PIJ90N2"], ["AST-1046", "AST-1055"]),
    ("BS-EMAIL-01", "Corporate Email", "Corporate Email", "Corporate mailboxes and calendaring.", "PQ9K7ID", "P7IT004", "tier_2", 5400, ["PIJ90N3"], ["AST-1047"]),
    ("BS-CLOUD-01", "Cloud Infrastructure", "Cloud Infrastructure", "Production AWS estate and remote access path.", "PQ9K7I9", "P5SEC02", "tier_2", 1200, ["PIJ90N4", "PIJ90N8"], ["AST-1048", "AST-1053", "AST-1054"]),
    ("BS-ENDPOINT-01", "Managed Endpoints", "Managed Endpoints", "Managed laptops and workstations with EDR protection.", "PQ9K7I9", "P7K9L2M", "tier_2", 6400, ["PIJ90N5"], ["AST-1049"]),
    ("BS-DW-01", "Analytics Warehouse", "Analytics Warehouse", "Population-health and analytics data warehouse.", "PQ9K7I9", "PBENG08", "tier_3", 900, ["PIJ90N6"], ["AST-1050"]),
    ("BS-WEB-01", "Public Website", "Public Website", "Public information website and marketing content.", "PQ9K7IE", "P8APP05", "tier_3", 15200, ["PIJ90N9"], ["AST-1051", "AST-1052"]),
]


def _seed_business_services() -> Dict[str, BusinessService]:
    """Build the shipped customer-visible capabilities."""
    result: Dict[str, BusinessService] = {}
    for row in _BUSINESS_SERVICE_SEED:
        bid, name, component, description, team_id, poc, criticality, subscribers, service_ids, asset_ids = row
        bs = BusinessService(
            id=bid,
            name=name,
            description=description,
            team_id=team_id,
            point_of_contact_responder_id=poc,
            criticality=criticality,
            component_name=component,
            status="operational",
            status_updated_at=None,
            status_updated_by_incident_id=None,
            service_ids=list(service_ids),
            asset_ids=list(asset_ids),
            customer_facing=True,
            subscriber_count=subscribers,
        )
        result[bid] = bs
    return result


_ASSET_SEED = [
    ("AST-1042", "FIN-DB-02 Reporting Database", "database", "BS-ERP-01", "P7K9L2M", "production", ["personal_data", "phi", "financial_records"], 124000, True, True, False, {"EU": 240, "US-CA": 1260, "US-NY": 5400, "US-TX": 810, "US-FL": 640}, "none"),
    ("AST-1043", "Financial Reporting Application Server", "application", "BS-ERP-01", "P8APP05", "production", ["internal", "financial_records"], 0, False, False, False, {}, "kms_managed"),
    ("AST-1044", "Okta Tenant Directory", "saas_tenant", "BS-IAM-01", "P3MN8Q4", "production", ["personal_data", "credentials_and_secrets"], 18400, True, False, False, {"EU": 3120, "US-CA": 2210, "US-NY": 4880, "US-TX": 1620, "US-FL": 940, "US-WA": 610}, "aes_256"),
    ("AST-1045", "Identity Vault Backup", "backup_media", "BS-IAM-01", "P5SEC02", "production", ["personal_data", "credentials_and_secrets"], 18400, True, False, False, {"EU": 3120, "US-CA": 2210, "US-NY": 4880}, "aes_256"),
    ("AST-1046", "Patient Portal API Database", "database", "BS-PAT-01", "P8APP05", "production", ["personal_data", "phi", "special_category_personal_data"], 68000, True, True, False, {"EU": 120, "US-CA": 8400, "US-NY": 6100, "US-FL": 2300, "US-TX": 1900}, "none"),
    ("AST-1047", "Corporate Mail Tenant", "email_tenant", "BS-EMAIL-01", "P7IT004", "production", ["internal", "confidential", "personal_data"], 6200, True, False, False, {"EU": 900, "US-CA": 1200, "US-NY": 1100}, "kms_managed"),
    ("AST-1048", "AWS Production Account", "cloud_account", "BS-CLOUD-01", "P5SEC02", "production", ["internal", "credentials_and_secrets"], 0, False, False, False, {}, "kms_managed"),
    ("AST-1049", "Endpoint Fleet Management", "endpoint", "BS-ENDPOINT-01", "P7K9L2M", "corporate", ["internal", "personal_data"], 12400, True, False, False, {"EU": 600, "US-CA": 2800, "US-NY": 2400}, "aes_256"),
    ("AST-1050", "Analytics Warehouse", "database", "BS-DW-01", "PBENG08", "production", ["confidential", "personal_data", "financial_records"], 420000, True, False, False, {"EU": 2600, "US-CA": 7800, "US-NY": 5200, "US-TX": 3100, "US-CO": 540, "US-WA": 760}, "none"),
    ("AST-1051", "Public Website CMS", "application", "BS-WEB-01", "P8APP05", "production", ["public", "internal"], 0, False, False, False, {}, "none"),
    ("AST-1052", "Marketing File Share", "file_share", "BS-WEB-01", "P8APP05", "corporate", ["internal", "personal_data"], 5200, True, False, False, {"EU": 1800, "US-CA": 900, "US-IL": 700}, "none"),
    ("AST-1053", "Backup Media Vault", "backup_media", "BS-CLOUD-01", "P5SEC02", "production", ["confidential", "personal_data", "phi"], 90000, True, True, False, {"EU": 2000, "US-CA": 4200, "US-NY": 3800}, "kms_managed"),
    ("AST-1054", "VPN Concentrator Configuration", "network_device", "BS-CLOUD-01", "P7IT004", "production", ["credentials_and_secrets"], 0, False, False, False, {}, "none"),
    ("AST-1055", "Payment Gateway Bridge", "application", "BS-PAT-01", "P8APP05", "production", ["cardholder_data", "personal_data"], 31000, True, False, True, {"EU": 300, "US-CA": 6200, "US-NY": 5400, "US-FL": 2100}, "none"),
]


def _seed_information_assets() -> Dict[str, InformationAsset]:
    """Build the shipped information-asset inventory."""
    result: Dict[str, InformationAsset] = {}
    for row in _ASSET_SEED:
        (
            asset_id,
            name,
            asset_type,
            business_service_id,
            owner_id,
            environment,
            classifications,
            records_count,
            personal,
            phi,
            cardholder,
            jurisdictions,
            encryption,
        ) = row
        asset = InformationAsset(
            id=asset_id,
            name=name,
            type=asset_type,
            business_service_id=business_service_id,
            owner_responder_id=owner_id,
            environment=environment,
            data_classifications=list(classifications),
            records_count=records_count,
            contains_personal_data=personal,
            contains_phi=phi,
            contains_cardholder_data=cardholder,
            individual_count_by_jurisdiction=dict(jurisdictions),
            encryption_at_rest=encryption,
            encryption_keys_compromised=False,
            last_assessed_at=None,
        )
        result[asset_id] = asset
    return result


_ALERT_SEED = [
    ("P5IPN6U", "2026-03-02T13:35:00Z", "triggered", None, "falcon:detect:7c1f9a2be4d8", "critical", "PIJ90N7", "Q02JTS7", "CrowdStrike Falcon", "Ransomware on-host encryption behaviour on FIN-DB-02", ("Ransomware", "Detection", "LockBit encryption attempt", "critical"), {"hostname": "FIN-DB-02", "process": "vssadmin.exe"}),
    ("P5IPN6V", "2026-03-02T13:36:20Z", "triggered", None, "falcon:detect:8d2b3c4e5f60", "critical", "PIJ90N7", "Q02JTS7", "CrowdStrike Falcon", "Suspicious persistence service created on FIN-DB-02", ("Persistence", "Detection", "LockBitSvc service install", "critical"), {"hostname": "FIN-DB-02", "service": "LockBitSvc"}),
    ("P5IPN6W", "2026-03-02T13:37:05Z", "triggered", None, "falcon:detect:9e3c4d5f6071", "error", "PIJ90N7", "Q02JTS7", "CrowdStrike Falcon", "Shadow copy deletion observed on FIN-DB-02", ("Impact", "Detection", "Shadow copy deletion", "error"), {"hostname": "FIN-DB-02", "command": "wmic shadowcopy delete"}),
    ("P5IPN7A", "2026-03-02T09:12:44Z", "resolved", "2026-03-02T09:18:03Z", "okta:risk:impossible_travel:acct0481", "error", "PIJ90N1", "Q02JTR2", "Okta", "Impossible-travel sign-in for workforce account acct0481", ("Risk", "Detection", "Impossible travel", "error"), {"account": "acct0481", "asn": "AS9009"}),
    ("P5IPN7B", "2026-03-02T09:13:02Z", "resolved", "2026-03-02T09:18:03Z", "okta:risk:impossible_travel:acct0512", "error", "PIJ90N1", "Q02JTR2", "Okta", "Impossible-travel sign-in for workforce account acct0512", ("Risk", "Detection", "Impossible travel", "error"), {"account": "acct0512", "asn": "AS9009"}),
    ("P5IPN7C", "2026-03-02T09:14:31Z", "resolved", "2026-03-02T09:18:03Z", "okta:risk:impossible_travel:acct0668", "warning", "PIJ90N1", "Q02JTR2", "Okta", "Impossible-travel sign-in for workforce account acct0668", ("Risk", "Detection", "Impossible travel", "warning"), {"account": "acct0668", "asn": "AS20473"}),
    ("P5IPN7D", "2026-03-02T09:15:12Z", "resolved", "2026-03-02T09:18:03Z", "okta:risk:impossible_travel:acct0793", "warning", "PIJ90N1", "Q02JTR2", "Okta", "Impossible-travel sign-in for workforce account acct0793", ("Risk", "Detection", "Impossible travel", "warning"), {"account": "acct0793", "asn": "AS20473"}),
    ("P5IPN8A", "2026-03-02T13:58:12Z", "triggered", None, "guardduty:finding:stealth_iam_user:20260302", "critical", "PIJ90N4", None, "AWS GuardDuty", "Stealth IAM user created in the production AWS account", ("Stealth", "Finding", "Stealth IAM user", "critical"), {"account": "123456789012", "user": "svc-ops-temp"}),
    ("P5IPN8B", "2026-03-02T13:44:03Z", "triggered", None, "defender:alert:malicious_url_delivery:20260302", "warning", "PIJ90N3", None, "Microsoft Defender", "Malicious URL delivered to three corporate mailboxes", ("Malware", "Alert", "Malicious URL click", "warning"), {"recipients": "3", "sender": "billing@invoice-secure.example"}),
    ("P5IPN8C", "2026-03-02T13:22:47Z", "triggered", None, "zscaler:alert:blocked_malware_download:20260302", "warning", "PIJ90N9", None, "Zscaler Internet Access", "Blocked malicious payload download from a news portal", ("Malware", "Alert", "Blocked malware download", "warning"), {"url": "hxxps://cdn-news.example/dp.js"}),
    ("P5IPN8D", "2026-03-02T12:05:19Z", "triggered", None, "splunk_es:alert:anomalous_data_egress:20260302", "error", "PIJ90N6", None, "Splunk Enterprise Security", "Anomalous outbound data volume from the analytics warehouse", ("Exfiltration", "Correlation", "Anomalous data egress", "error"), {"host": "DW-ETL-01", "bytes_out": "48200000000"}),
]


def _seed_alerts() -> Dict[str, Alert]:
    """Build the shipped detection stream."""
    result: Dict[str, Alert] = {}
    for row in _ALERT_SEED:
        (
            alert_id,
            created_at,
            status,
            resolved_at,
            alert_key,
            severity,
            service_id,
            incident_id,
            source,
            summary,
            cef,
            details,
        ) = row
        event_class_id, event_class, name, cef_severity = cef
        alert = Alert(
            id=alert_id,
            created_at=created_at,
            resolved_at=resolved_at,
            status=status,
            alert_key=alert_key,
            severity=severity,
            service_id=service_id,
            incident_id=incident_id,
            source_integration=source,
            summary=summary,
            body=AlertBody(
                cef_details=AlertCefDetails(
                    source_identity=source,
                    device_event_class_id=event_class_id,
                    event_class=event_class,
                    name=name,
                    severity=cef_severity,
                ),
                details=dict(details),
            ),
        )
        result[alert_id] = alert
    return result


def _seed_incidents() -> Dict[str, Incident]:
    """Build the shipped incidents."""
    rows = [
        {
            "id": "Q02JTS7",
            "incident_number": 4471,
            "title": "Ransomware execution on FIN-DB-02 (financial reporting database)",
            "body": {
                "type": "incident_body",
                "details": "Falcon detected on-host encryption behaviour consistent with ransomware on FIN-DB-02. Host isolated by automation ticket SOAR-88412.",
            },
            "status": "triggered",
            "urgency": "high",
            "priority": {"id": "P1T1", "type": "priority_reference", "summary": "P1 - Critical"},
            "incident_category": "ransomware",
            "security_incident": True,
            "incident_key": "falcon:detect:7c1f9a2be4d8",
            "created_at": "2026-03-02T13:35:00Z",
            "updated_at": "2026-03-02T13:44:19Z",
            "last_status_change_at": "2026-03-02T13:35:00Z",
            "last_status_change_by": {"id": "PAANL07", "type": "user_reference", "summary": "Grace Odum"},
            "service_id": "PIJ90N7",
            "business_service_id": "BS-ERP-01",
            "escalation_policy": {"id": "PQ9K7I8", "type": "escalation_policy_reference", "summary": POLICY_NAMES["PQ9K7I8"]},
            "teams": [{"id": "PQ9K7I8", "type": "team_reference", "summary": "Security Operations Center"}],
            "escalation_level": 1,
            "assignments": [{"at": "2026-03-02T13:35:00Z", "assignee": {"id": "PAANL07", "type": "user_reference", "summary": "Grace Odum"}}],
            "acknowledgements": [],
            "alert_counts": {"all": 3, "triggered": 3, "resolved": 0},
            "detection_source": "CrowdStrike Falcon",
        },
        {
            "id": "Q02JTR2",
            "incident_number": 4470,
            "title": "Impossible-travel sign-ins for four Okta accounts",
            "body": {
                "type": "incident_body",
                "details": "Okta risk engine flagged sign-ins from two ASNs with no prior history for four workforce accounts; sessions revoked.",
            },
            "status": "acknowledged",
            "urgency": "high",
            "priority": {"id": "P2H2", "type": "priority_reference", "summary": "P2 - High"},
            "incident_category": "credential_stuffing",
            "security_incident": True,
            "incident_key": "okta:risk:impossible_travel:20260302",
            "created_at": "2026-03-02T09:12:44Z",
            "updated_at": "2026-03-02T09:18:03Z",
            "last_status_change_at": "2026-03-02T09:18:03Z",
            "last_status_change_by": {"id": "P3MN8Q4", "type": "user_reference", "summary": "Priya Raghunathan"},
            "service_id": "PIJ90N1",
            "business_service_id": "BS-IAM-01",
            "escalation_policy": {"id": "PQ9K7I8", "type": "escalation_policy_reference", "summary": POLICY_NAMES["PQ9K7I8"]},
            "teams": [{"id": "PQ9K7IA", "type": "team_reference", "summary": "Identity & Access Management"}],
            "escalation_level": 1,
            "assignments": [{"at": "2026-03-02T09:12:44Z", "assignee": {"id": "P3MN8Q4", "type": "user_reference", "summary": "Priya Raghunathan"}}],
            "acknowledgements": [{"at": "2026-03-02T09:18:03Z", "acknowledger": {"id": "P3MN8Q4", "type": "user_reference", "summary": "Priya Raghunathan"}}],
            "alert_counts": {"all": 4, "triggered": 0, "resolved": 4},
            "detection_source": "Okta",
        },
    ]
    result: Dict[str, Incident] = {}
    for row in rows:
        incident = Incident(**row)
        result[incident.id] = incident
    return result


def _seed_incident_log_entries() -> Dict[str, IncidentLogEntry]:
    """Build the shipped append-only incident timelines."""
    rows = [
        ("R4TG0001", "trigger_log_entry", "2026-03-02T09:12:44Z", "Q02JTR2", ("P9OKTA01", "integration_reference", "Okta"), None, "triggered", None, None, "P5IPN7A"),
        ("R4TG0002", "assign_log_entry", "2026-03-02T09:12:44Z", "Q02JTR2", ("P9OKTA01", "integration_reference", "Okta"), "triggered", "triggered", 1, "P3MN8Q4", None),
        ("R4TG0003", "acknowledge_log_entry", "2026-03-02T09:18:03Z", "Q02JTR2", ("P3MN8Q4", "user_reference", "Priya Raghunathan"), "triggered", "acknowledged", 1, "P3MN8Q4", None),
        ("R4TG0004", "trigger_log_entry", "2026-03-02T13:35:00Z", "Q02JTS7", ("P9FALC01", "integration_reference", "CrowdStrike Falcon"), None, "triggered", None, None, "P5IPN6U"),
        ("R4TG0005", "assign_log_entry", "2026-03-02T13:35:00Z", "Q02JTS7", ("P9FALC01", "integration_reference", "CrowdStrike Falcon"), "triggered", "triggered", 1, "PAANL07", None),
        ("R4TG0006", "notify_log_entry", "2026-03-02T13:35:00Z", "Q02JTS7", ("PAANL07", "user_reference", "Grace Odum"), "triggered", "triggered", 1, "PAANL07", None),
    ]
    result: Dict[str, IncidentLogEntry] = {}
    for row in rows:
        (
            entry_id,
            entry_type,
            created_at,
            incident_id,
            agent,
            previous_status,
            new_status,
            level,
            assignee_id,
            alert_id,
        ) = row
        entry = IncidentLogEntry(
            id=entry_id,
            type=entry_type,
            created_at=created_at,
            incident_id=incident_id,
            agent=UserRef(id=agent[0], type=agent[1], summary=agent[2]),
            channel="api",
            previous_status=previous_status,
            new_status=new_status,
            escalation_level=level,
            assignee_id=assignee_id,
            alert_id=alert_id,
        )
        result[entry_id] = entry
    return result


def _seed_response_actions() -> Dict[str, ResponseAction]:
    """Build the shipped response actions."""
    action = ResponseAction(
        id="RA-2026-0088",
        incident_id="Q02JTS7",
        asset_id="AST-1042",
        target="FIN-DB-02",
        action_type="isolate_endpoint",
        phase="containment",
        status="executed",
        requested_by_responder_id="P7K9L2M",
        executed_by="P7K9L2M",
        executed_at="2026-03-02T13:44:19Z",
        notes="Network isolation applied via CrowdStrike RTR; host left online for memory capture.",
        automation_runbook="SOAR-88412",
    )
    return {action.id: action}


class MainModel(BaseModel):
    """Complete desk state."""

    current_time: str = Field(default="2026-03-02T14:00:00Z", description="Environment clock (RFC 3339).")
    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Singleton desk configuration.")
    responders: Dict[str, Responder] = Field(default_factory=_seed_responders, description="SOC roster keyed by responder id.")
    schedules: Dict[str, Schedule] = Field(default_factory=_seed_schedules, description="On-call schedules keyed by schedule id.")
    escalation_policies: Dict[str, EscalationPolicy] = Field(default_factory=_seed_escalation_policies, description="Escalation policies keyed by id.")
    services: Dict[str, Service] = Field(default_factory=_seed_services, description="Monitored services keyed by service id.")
    business_services: Dict[str, BusinessService] = Field(default_factory=_seed_business_services, description="Customer-visible capabilities keyed by id.")
    information_assets: Dict[str, InformationAsset] = Field(default_factory=_seed_information_assets, description="Information assets keyed by asset id.")
    alerts: Dict[str, Alert] = Field(default_factory=_seed_alerts, description="Detection alerts keyed by alert id.")
    incidents: Dict[str, Incident] = Field(default_factory=_seed_incidents, description="Incidents keyed by incident id.")
    incident_log_entries: Dict[str, IncidentLogEntry] = Field(default_factory=_seed_incident_log_entries, description="Append-only log entries keyed by id.")
    response_actions: Dict[str, ResponseAction] = Field(default_factory=_seed_response_actions, description="Response actions keyed by action id.")
    incident_updates: Dict[str, IncidentUpdate] = Field(default_factory=dict, description="Status-page updates keyed by update id.")
    breach_assessments: Dict[str, BreachAssessment] = Field(default_factory=dict, description="Breach assessments keyed by id.")
    privacy_notifications: Dict[str, PrivacyNotification] = Field(default_factory=dict, description="Privacy notifications keyed by id.")
    post_incident_reviews: Dict[str, PostIncidentReview] = Field(default_factory=dict, description="Post-incident reviews keyed by id.")
    incident_seq: int = Field(default=4471, ge=0, description="Last allocated incident number.")
    ba_seq: int = Field(default=0, ge=0, description="Last allocated breach assessment suffix.")
    pn_seq: int = Field(default=0, ge=0, description="Last allocated privacy notification suffix.")
    pir_seq: int = Field(default=0, ge=0, description="Last allocated post-incident review suffix.")
    ca_seq: int = Field(default=0, ge=0, description="Last allocated corrective action suffix.")
    ra_seq: int = Field(default=88, ge=0, description="Last allocated response action suffix.")
    upd_seq: int = Field(default=0, ge=0, description="Last allocated incident update suffix.")
    log_seq: int = Field(default=6, ge=0, description="Last allocated log entry suffix.")
    id_seq: int = Field(default=0, ge=0, description="Allocator for new 7-character object ids.")


DATABASE_SCHEMA = [
    Holiday,
    PrivacyOfficer,
    SupervisoryAuthority,
    CyberInsurance,
    BusinessDayDefinitions,
    DeskProfile,
    TeamRef,
    ContactMethod,
    Responder,
    Schedule,
    ScheduleRef,
    EscalationTarget,
    EscalationRule,
    EscalationPolicy,
    EscalationPolicyRef,
    IncidentUrgencyRule,
    SupportHours,
    IntegrationType,
    Service,
    BusinessService,
    InformationAsset,
    AlertCefDetails,
    AlertBody,
    Alert,
    IncidentBody,
    PriorityRef,
    UserRef,
    ServiceRef,
    BusinessServiceRef,
    Assignment,
    Acknowledgement,
    AlertCounts,
    Incident,
    IncidentLogEntry,
    ResponseAction,
    AffectedComponent,
    IncidentUpdate,
    Obligation,
    BreachAssessment,
    PrivacyNotification,
    ActionItem,
    PostIncidentReview,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/desk_profile",
        "/responders",
        "/schedules",
        "/escalation_policies",
        "/services",
        "/business_services",
        "/information_assets",
        "/alerts",
        "/incidents",
        "/incident_log_entries",
        "/response_actions",
        "/incident_updates",
        "/breach_assessments",
        "/privacy_notifications",
        "/post_incident_reviews",
        "/current_time",
    ],
    "advance": [
        "/incidents/*/status",
        "/incidents/*/resolution_code",
        "/alerts/*/status",
        "/incident_updates",
        "/business_services/*/status",
        "/privacy_notifications/*/status",
        "/privacy_notifications/*/acknowledged_at",
        "/privacy_notifications/*/reference_number",
        "/privacy_notifications/*/follow_up_due_at",
        "/privacy_notifications/*/response_notes",
        "/response_actions/*/status",
        "/post_incident_reviews/*/status",
        "/post_incident_reviews/*/action_items",
        "/breach_assessments/*/status",
    ],
    "protected": [
        "/desk_profile/desk_id",
        "/desk_profile/organization_name",
        "/incidents/*/id",
        "/incidents/*/incident_number",
        "/incidents/*/created_at",
        "/privacy_notifications/*/obligation_id",
        "/privacy_notifications/*/due_at",
        "/breach_assessments/*/incident_id",
        "/breach_assessments/*/version",
    ],
    "collections": {
        "/incidents": {"key": "id"},
        "/alerts": {"key": "id"},
        "/incident_log_entries": {"key": "id"},
        "/response_actions": {"key": "id"},
        "/incident_updates": {"key": "id"},
        "/breach_assessments": {"key": "id"},
        "/privacy_notifications": {"key": "id"},
        "/post_incident_reviews": {"key": "id"},
        "/responders": {"key": "id"},
        "/services": {"key": "id"},
        "/business_services": {"key": "id"},
        "/information_assets": {"key": "id"},
        "/schedules": {"key": "id"},
        "/escalation_policies": {"key": "id"},
    },
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

_ID_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _parse_ts(value: str) -> Optional[datetime]:
    """Parse an RFC 3339 timestamp into an aware UTC datetime, or None."""
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_ts(value: datetime) -> str:
    """Format an aware datetime as an RFC 3339 UTC string with a Z suffix."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _timestamp(value: str) -> datetime:
    """Parse a timestamp that the caller has already validated, defaulting to the epoch."""
    parsed = _parse_ts(value)
    return parsed if parsed is not None else datetime(1970, 1, 1, tzinfo=timezone.utc)


def _parse_date(value: str) -> Optional[datetime]:
    """Parse a YYYY-MM-DD date into an aware UTC datetime at midnight, or None."""
    if not value:
        return None
    try:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d")
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc)


def _is_business_day(day: datetime, holidays: set) -> bool:
    """Whether a date is a weekday and not in the holiday set."""
    return day.weekday() < 5 and day.strftime("%Y-%m-%d") not in holidays


def _add_business_days(start: datetime, days: int, holidays: set) -> datetime:
    """Roll forward N business days, skipping weekends and holidays."""
    current = start
    remaining = max(days, 0)
    while remaining > 0:
        current = current + timedelta(days=1)
        if _is_business_day(current, holidays):
            remaining -= 1
    while not _is_business_day(current, holidays):
        current = current + timedelta(days=1)
    return current


def _json_safe(value):
    """Convert a nested structure of models/lists/dicts into JSON-safe primitives."""
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


class _Ref:
    """Small helper building PagerDuty-style reference dictionaries."""

    @staticmethod
    def user(responder: Optional[Responder]) -> dict:
        if responder is None:
            return {"id": "", "type": "user_reference", "summary": ""}
        return {"id": responder.id, "type": "user_reference", "summary": responder.name}

    @staticmethod
    def integration(name: str, integration_id: str = "P9RQ2X1") -> dict:
        return {"id": integration_id, "type": "integration_reference", "summary": name}

    @staticmethod
    def service(service: Optional[Service]) -> dict:
        if service is None:
            return {"id": "", "type": "service_reference", "summary": ""}
        return {"id": service.id, "type": "service_reference", "summary": service.name}

    @staticmethod
    def business_service(bs: Optional[BusinessService]) -> dict:
        if bs is None:
            return {"id": "", "type": "business_service_reference", "summary": ""}
        return {"id": bs.id, "type": "business_service_reference", "summary": bs.name}

    @staticmethod
    def schedule(schedule: Optional[Schedule]) -> dict:
        if schedule is None:
            return {"id": "", "type": "schedule_reference", "summary": ""}
        return {"id": schedule.id, "type": "schedule_reference", "summary": schedule.name}

    @staticmethod
    def policy(policy: Optional[EscalationPolicy]) -> dict:
        if policy is None:
            return {"id": "", "type": "escalation_policy_reference", "summary": ""}
        return {"id": policy.id, "type": "escalation_policy_reference", "summary": policy.name}


def _error(message_key: str, detail: str) -> dict:
    """Build the PagerDuty-style error envelope."""
    return {
        "error": {
            "message": message_key,
            "code": ERROR_CODES.get(message_key, 2001),
            "errors": [detail],
        }
    }


def _bad_request(detail: str) -> dict:
    return _error("Invalid Input Provided", detail)


def _not_found(detail: str) -> dict:
    return _error("Not Found", detail)


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class SecurityIncidentResponseDesk:
    """SOC incident-response and privacy-breach notification desk."""

    def __init__(self, config: dict):
        """Initialise the environment; all state lives in self.config."""
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _timestamp(self.config.current_time)

    def _holidays(self) -> set:
        return {h.date for h in self.config.desk_profile.holidays}

    def _new_object_id(self) -> str:
        """Allocate a deterministic 7-character uppercase alphanumeric object id."""
        while True:
            self.config.id_seq += 1
            value = self.config.id_seq
            chars = []
            for _ in range(7):
                chars.append(_ID_ALPHABET[value % 36])
                value //= 36
            candidate = "Z" + "".join(reversed(chars[0:6]))
            taken = (
                candidate in self.config.incidents
                or candidate in self.config.alerts
                or candidate in self.config.responders
                or candidate in self.config.services
                or candidate in self.config.incident_log_entries
                or candidate in self.config.response_actions
                or candidate in self.config.incident_updates
                or candidate in self.config.business_services
                or candidate in self.config.information_assets
                or candidate in self.config.schedules
                or candidate in self.config.escalation_policies
            )
            if not taken:
                return candidate

    def _new_alert_id(self) -> str:
        return self._new_object_id()

    def _log_id(self) -> str:
        self.config.log_seq += 1
        return "R4TG" + str(self.config.log_seq).zfill(4)

    def _update_id(self) -> str:
        self.config.upd_seq += 1
        return "upd" + str(self.config.upd_seq).zfill(10)

    def _ba_id(self) -> str:
        self.config.ba_seq += 1
        return "BA-2026-" + str(self.config.ba_seq).zfill(4)

    def _pn_id(self) -> str:
        self.config.pn_seq += 1
        return "PN-2026-" + str(self.config.pn_seq).zfill(4)

    def _pir_id(self) -> str:
        self.config.pir_seq += 1
        return "PIR-2026-" + str(self.config.pir_seq).zfill(4)

    def _ca_id(self) -> str:
        self.config.ca_seq += 1
        return "CA-2026-" + str(self.config.ca_seq).zfill(4)

    def _ra_id(self) -> str:
        self.config.ra_seq += 1
        return "RA-2026-" + str(self.config.ra_seq).zfill(4)

    def _responder(self, responder_id: Optional[str]) -> Optional[Responder]:
        if not responder_id:
            return None
        return self.config.responders.get(responder_id)

    def _policy(self, policy_id: Optional[str]) -> Optional[EscalationPolicy]:
        if not policy_id:
            return None
        return self.config.escalation_policies.get(policy_id)

    def _append_log(
        self,
        incident_id: str,
        entry_type: str,
        agent: dict,
        channel: str = "api",
        previous_status: Optional[str] = None,
        new_status: Optional[str] = None,
        escalation_level: Optional[int] = None,
        assignee_id: Optional[str] = None,
        note: Optional[str] = None,
        alert_id: Optional[str] = None,
    ) -> IncidentLogEntry:
        """Append one append-only incident log entry."""
        entry = IncidentLogEntry(
            id=self._log_id(),
            type=entry_type,
            created_at=self._now(),
            incident_id=incident_id,
            agent=UserRef(
                id=agent.get("id", ""),
                type=agent.get("type", "user_reference"),
                summary=agent.get("summary", ""),
            ),
            channel=channel,
            note=note,
            previous_status=previous_status,
            new_status=new_status,
            escalation_level=escalation_level,
            assignee_id=assignee_id,
            alert_id=alert_id,
        )
        self.config.incident_log_entries[entry.id] = entry
        return entry

    def _integration_agent(self, name: Optional[str]) -> dict:
        return _Ref.integration(name or "Desk API", self._integration_id_for(name))

    def _integration_id_for(self, name: Optional[str]) -> str:
        if not name:
            return "P9API01"
        for service in sorted(self.config.services):
            for integration in self.config.services[service].integration_types:
                if integration.label.lower() == name.lower():
                    return integration.id
        return "P9API01"

    def _on_call_rows(self, at: Optional[str] = None) -> List[dict]:
        """Resolve the current on-call rows for every escalation policy level."""
        policy_ids = sorted(self.config.escalation_policies)
        rows: List[dict] = []
        for policy_id in policy_ids:
            policy = self.config.escalation_policies[policy_id]
            for index, rule in enumerate(policy.escalation_rules):
                level = index + 1
                for target in rule.targets:
                    if target.type == "user_reference":
                        responder = self.config.responders.get(target.id)
                        if responder is None:
                            continue
                        rows.append(
                            {
                                "escalation_policy": _Ref.policy(policy),
                                "escalation_level": level,
                                "schedule": _Ref.schedule(None),
                                "user": _Ref.user(responder),
                                "start": self.config.current_time,
                                "end": self.config.current_time,
                            }
                        )
                    else:
                        schedule = self.config.schedules.get(target.id)
                        user_ids = schedule.user_ids if schedule is not None else []
                        for uid in user_ids:
                            responder = self.config.responders.get(uid)
                            if responder is None or not responder.active:
                                continue
                            rows.append(
                                {
                                    "escalation_policy": _Ref.policy(policy),
                                    "escalation_level": level,
                                    "schedule": _Ref.schedule(schedule),
                                    "user": _Ref.user(responder),
                                    "start": self.config.current_time,
                                    "end": self.config.current_time,
                                }
                            )
        return rows

    def _resolve_level_target(self, policy_id: str, level: int) -> Optional[Responder]:
        """Resolve the on-call responder for a policy level via the on-call rows."""
        rows = self._on_call_rows()
        for row in rows:
            if (
                row["escalation_policy"]["id"] == policy_id
                and row["escalation_level"] == level
            ):
                responder = self.config.responders.get(row["user"]["id"])
                if responder is not None and responder.active:
                    return responder
        return None

    def _alert_counts(self, incident_id: str) -> AlertCounts:
        attached = [a for a in self.config.alerts.values() if a.incident_id == incident_id]
        triggered = [a for a in attached if a.status == "triggered"]
        return AlertCounts(
            all=len(attached),
            triggered=len(triggered),
            resolved=len(attached) - len(triggered),
        )

    def _refresh_alert_counts(self, incident: Incident) -> None:
        incident.alert_counts = self._alert_counts(incident.id)

    def _incident_view(self, incident: Incident) -> dict:
        """Build the PagerDuty-shaped incident view."""
        service = self.config.services.get(incident.service_id)
        bs = self.config.business_services.get(incident.business_service_id)
        view = incident.model_dump()
        view["service"] = _Ref.service(service)
        view["business_service"] = _Ref.business_service(bs)
        view["escalation_policy"] = _Ref.policy(self._policy(incident.escalation_policy.id))
        if not view["escalation_policy"]["id"]:
            view["escalation_policy"] = incident.escalation_policy.model_dump()
        view["incident_type"] = {
            "name": "security_incident" if incident.security_incident else "availability_incident",
            "type": "incident_type",
        }
        view["resolve_reason"] = None
        return view

    def _paginate(self, rows: List[dict], limit: Optional[int], offset: Optional[int]) -> tuple:
        cap = 25 if limit is None else max(1, min(int(limit), 100))
        start = 0 if offset is None else max(0, int(offset))
        window = rows[start : start + cap]
        more = start + cap < len(rows)
        return window, cap, start, more

    def _envelope(self, key: str, rows: List[dict], limit: Optional[int], offset: Optional[int]) -> dict:
        window, cap, start, more = self._paginate(rows, limit, offset)
        return {key: window, "limit": cap, "offset": start, "more": more}

    def _update_statuses_by_incident(self, incident_id: str) -> List[str]:
        entries = [u for u in self.config.incident_updates.values() if u.incident_id == incident_id]
        entries.sort(key=lambda u: (u.created_at, u.id))
        return [u.status for u in entries]

    def _period_bounds(self, value: Optional[str]):
        return _parse_ts(value) if value else None

    def _validate_iso(self, value: Optional[str], label: str):
        """Return (datetime, None) or (None, error-envelope) for an optional timestamp."""
        if value is None or value == "":
            return None, None
        parsed = _parse_ts(value)
        if parsed is None:
            return None, _bad_request(f"{label} must be an RFC 3339 timestamp such as 2026-03-02T14:00:00Z; got '{value}'.")
        return parsed, None

    # ------------------------------------------------------------------ #
    # Reference data accessors
    # ------------------------------------------------------------------ #

    def _categories(self) -> Dict[str, list]:
        return {
            "incident_priorities": INCIDENT_PRIORITIES,
            "alert_severities": list(ALERT_SEVERITIES),
            "incident_statuses": list(INCIDENT_STATUSES),
            "incident_urgencies": list(INCIDENT_URGENCIES),
            "incident_categories": list(INCIDENT_CATEGORIES),
            "resolution_codes": list(RESOLUTION_CODES),
            "data_classifications": list(DATA_CLASSIFICATIONS),
            "response_action_types": [
                {"type": name, "phase": phase} for name, phase in sorted(ACTION_PHASE_BY_TYPE.items())
            ],
            "component_statuses": list(COMPONENT_STATUSES),
            "public_update_statuses": list(PUBLIC_UPDATE_STATUSES),
            "notification_recipient_types": list(NOTIFICATION_RECIPIENT_TYPES),
            "regulatory_clock_catalog": REGULATORY_CLOCK_CATALOG,
            "teams": TEAMS,
            "contact_method_types": list(CONTACT_METHOD_TYPES),
            "escalation_target_types": list(ESCALATION_TARGET_TYPES),
        }

    # ------------------------------------------------------------------ #
    # 1. Desk context and discovery
    # ------------------------------------------------------------------ #

    @tool
    def get_desk_profile(self) -> dict:
        """Read the desk identity, simulated clock, holiday calendar and regulatory posture.

        Returns:
            Dictionary with the single desk_profile record.
        """
        profile = self.config.desk_profile.model_copy(deep=True)
        profile.today = self.config.current_time[:10]
        profile.current_time = self.config.current_time
        return {"desk_profile": profile.model_dump()}

    @tool
    def get_reference_data(self, category: Optional[str] = None) -> dict:
        """Return desk vocabularies and legal rule tables for building valid parameters.

        Args:
            category: Optional single category name; omitted returns every category.

        Returns:
            Dictionary with a reference_data mapping of category to entries.
        """
        tables = self._categories()
        if category is None:
            payload = dict(tables)
            payload["error_codes"] = [
                {"code": 2001, "message": "Invalid Input Provided", "condition": "Malformed, missing or rule-violating input."},
                {"code": 2100, "message": "Not Found", "condition": "A referenced record id does not exist."},
            ]
            return {"reference_data": payload}
        if category not in tables:
            return _bad_request(
                f"Unknown reference category '{category}'. Valid categories: "
                + ", ".join(sorted(tables))
                + "."
            )
        return {"reference_data": {category: tables[category]}}

    @tool
    def list_responders(
        self,
        team_id: Optional[str] = None,
        role: Optional[str] = None,
        on_call_only: bool = False,
        escalation_policy_id: Optional[str] = None,
        name_contains: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List responders matching the supplied filters.

        Args:
            team_id: Only responders in this team.
            role: admin, manager, responder or observer.
            on_call_only: Restrict to responders currently on call.
            escalation_policy_id: Scope on_call_only to this escalation policy.
            name_contains: Case-insensitive substring of the responder name.
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            List envelope of responders with contact methods and team references.
        """
        if role is not None and role not in RESPONDER_ROLES:
            return _bad_request(
                f"role must be one of: {', '.join(RESPONDER_ROLES)}; got '{role}'."
            )
        on_call_ids = None
        if on_call_only:
            on_call_ids = []
            for row in self._on_call_rows():
                if escalation_policy_id is not None and row["escalation_policy"]["id"] != escalation_policy_id:
                    continue
                if row["user"]["id"] not in on_call_ids:
                    on_call_ids.append(row["user"]["id"])
        rows = []
        for rid in sorted(self.config.responders):
            responder = self.config.responders[rid]
            if team_id is not None and team_id not in [t.id for t in responder.teams]:
                continue
            if role is not None and responder.role != role:
                continue
            if on_call_ids is not None and responder.id not in on_call_ids:
                continue
            if name_contains is not None and name_contains.lower() not in responder.name.lower():
                continue
            rows.append(responder.model_dump())
        return self._envelope("responders", rows, limit, offset)

    @tool
    def list_services(
        self,
        status: Optional[str] = None,
        team_id: Optional[str] = None,
        business_service_id: Optional[str] = None,
        name_contains: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List monitored services with their escalation policy and timeout settings.

        Args:
            status: active, warning or disabled.
            team_id: Only services owned by this team.
            business_service_id: Only services backing this capability.
            name_contains: Case-insensitive substring of the service name.
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            List envelope of services.
        """
        if status is not None and status not in SERVICE_STATUSES:
            return _bad_request(f"status must be one of: {', '.join(SERVICE_STATUSES)}; got '{status}'.")
        rows = []
        for sid in sorted(self.config.services):
            service = self.config.services[sid]
            if status is not None and service.status != status:
                continue
            if team_id is not None and team_id not in [t.id for t in service.teams]:
                continue
            if business_service_id is not None and service.business_service_id != business_service_id:
                continue
            if name_contains is not None and name_contains.lower() not in service.name.lower():
                continue
            rows.append(service.model_dump())
        return self._envelope("services", rows, limit, offset)

    @tool
    def list_business_services(
        self,
        criticality: Optional[str] = None,
        customer_facing: Optional[bool] = None,
        name_contains: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List customer-visible capabilities with component name and status.

        Args:
            criticality: tier_1, tier_2 or tier_3.
            customer_facing: Only public-facing capabilities when true.
            name_contains: Case-insensitive substring of the capability or component name.
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            List envelope of business_services.
        """
        if criticality is not None and criticality not in CRITICALITIES:
            return _bad_request(f"criticality must be one of: {', '.join(CRITICALITIES)}; got '{criticality}'.")
        rows = []
        for bid in sorted(self.config.business_services):
            bs = self.config.business_services[bid]
            if criticality is not None and bs.criticality != criticality:
                continue
            if customer_facing is not None and bs.customer_facing is not customer_facing:
                continue
            if name_contains is not None:
                needle = name_contains.lower()
                if needle not in bs.name.lower() and needle not in bs.component_name.lower():
                    continue
            rows.append(bs.model_dump())
        return self._envelope("business_services", rows, limit, offset)

    @tool
    def list_assets(
        self,
        business_service_id: Optional[str] = None,
        data_classification: Optional[str] = None,
        environment: Optional[str] = None,
        name_contains: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List information assets with classifications, counts and encryption state.

        Args:
            business_service_id: Only assets backing this capability.
            data_classification: Only assets carrying this data class, e.g. phi.
            environment: production, staging or corporate.
            name_contains: Case-insensitive substring of the asset name.
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            List envelope of assets.
        """
        if data_classification is not None and data_classification not in DATA_CLASSIFICATIONS:
            return _bad_request(
                f"data_classification must be one of: {', '.join(DATA_CLASSIFICATIONS)}; got '{data_classification}'."
            )
        if environment is not None and environment not in ASSET_ENVIRONMENTS:
            return _bad_request(f"environment must be one of: {', '.join(ASSET_ENVIRONMENTS)}; got '{environment}'.")
        rows = []
        for aid in sorted(self.config.information_assets):
            asset = self.config.information_assets[aid]
            if business_service_id is not None and asset.business_service_id != business_service_id:
                continue
            if data_classification is not None and data_classification not in asset.data_classifications:
                continue
            if environment is not None and asset.environment != environment:
                continue
            if name_contains is not None and name_contains.lower() not in asset.name.lower():
                continue
            rows.append(asset.model_dump())
        return self._envelope("assets", rows, limit, offset)

    @tool
    def get_escalation_policy(self, escalation_policy_id: Optional[str] = None) -> dict:
        """Read an escalation policy's ordered rules, delays and loop count.

        Args:
            escalation_policy_id: Escalation policy id to read.

        Returns:
            Dictionary with the escalation_policy record.
        """
        if not escalation_policy_id:
            return _bad_request("escalation_policy_id is required.")
        policy = self._policy(escalation_policy_id)
        if policy is None:
            return _not_found(f"No escalation policy with id {escalation_policy_id} exists.")
        return {"escalation_policy": policy.model_dump()}

    @tool
    def list_on_calls(
        self,
        schedule_id: Optional[str] = None,
        escalation_policy_id: Optional[str] = None,
        user_id: Optional[str] = None,
        at: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Resolve the current on-call responder rows for assignment and escalation.

        Args:
            schedule_id: Only oncalls for this schedule.
            escalation_policy_id: Only oncalls for this escalation policy.
            user_id: Only oncalls held by this responder.
            at: Point in time to evaluate; defaults to current_time.
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            List envelope of on-call rows.
        """
        if at is not None:
            _parsed, err = self._validate_iso(at, "at")
            if err is not None:
                return err
        rows = []
        for row in self._on_call_rows(at):
            if schedule_id is not None and row["schedule"]["id"] != schedule_id:
                continue
            if escalation_policy_id is not None and row["escalation_policy"]["id"] != escalation_policy_id:
                continue
            if user_id is not None and row["user"]["id"] != user_id:
                continue
            rows.append(row)
        return self._envelope("oncalls", rows, limit, offset)

    # ------------------------------------------------------------------ #
    # Detection intake
    # ------------------------------------------------------------------ #

    @tool
    def list_alerts(
        self,
        status: Optional[str] = None,
        severity: Optional[str] = None,
        service_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        alert_key: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List detection alerts newest-first for triage.

        Args:
            status: triggered or resolved.
            severity: critical, error, warning or info.
            service_id: Only alerts for this service.
            incident_id: Only alerts attached to this incident.
            alert_key: Exact deduplication key match.
            since: Lower bound on created_at (RFC 3339).
            until: Upper bound on created_at (RFC 3339).
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            List envelope of alerts.
        """
        if status is not None and status not in ALERT_STATUSES:
            return _bad_request(f"status must be one of: {', '.join(ALERT_STATUSES)}; got '{status}'.")
        if severity is not None and severity not in ALERT_SEVERITIES:
            return _bad_request(f"severity must be one of: {', '.join(ALERT_SEVERITIES)}; got '{severity}'.")
        since_dt, err = self._validate_iso(since, "since")
        if err is not None:
            return err
        until_dt, err = self._validate_iso(until, "until")
        if err is not None:
            return err
        rows = []
        for aid in sorted(self.config.alerts):
            alert = self.config.alerts[aid]
            if status is not None and alert.status != status:
                continue
            if severity is not None and alert.severity != severity:
                continue
            if service_id is not None and alert.service_id != service_id:
                continue
            if incident_id is not None and alert.incident_id != incident_id:
                continue
            if alert_key is not None and alert.alert_key != alert_key:
                continue
            created = _timestamp(alert.created_at)
            if since_dt is not None and created < since_dt:
                continue
            if until_dt is not None and created > until_dt:
                continue
            rows.append(alert.model_dump())
        rows.sort(key=lambda a: (a["created_at"], a["id"]), reverse=True)
        return self._envelope("alerts", rows, limit, offset)

    @tool
    def trigger_incident(
        self,
        title: Optional[str] = None,
        service_id: Optional[str] = None,
        urgency: Optional[str] = None,
        priority_id: Optional[str] = None,
        incident_category: Optional[str] = None,
        security_incident: bool = True,
        body_details: Optional[str] = None,
        alert_ids: Optional[List[str]] = None,
        incident_key: Optional[str] = None,
        escalation_policy_id: Optional[str] = None,
        assignee_id: Optional[str] = None,
        detection_source: Optional[str] = None,
    ) -> dict:
        """Declare an incident, optionally attaching the alerts it groups.

        Args:
            title: Incident title; required.
            service_id: Service carrying the incident; required.
            urgency: high or low; defaults from the service's urgency rule.
            priority_id: Priority id from incident_priorities.
            incident_category: Category from incident_categories.
            security_incident: Whether this is a security rather than availability incident.
            body_details: Narrative stored in body.details.
            alert_ids: Alert ids to group into the incident.
            incident_key: Idempotency key; a repeat call returns the same incident.
            escalation_policy_id: Override the service's escalation policy.
            assignee_id: Explicit owner instead of the level-1 on-call target.
            detection_source: Named source that detected the incident.

        Returns:
            Dictionary with the created or existing incident.
        """
        if not title or not title.strip():
            return _bad_request("trigger_incident requires a non-empty title.")
        if not service_id:
            return _bad_request("trigger_incident requires service_id.")
        service = self.config.services.get(service_id)
        if service is None:
            return _not_found(f"No service with id {service_id} exists.")
        if urgency is not None and urgency not in INCIDENT_URGENCIES:
            return _bad_request(f"urgency must be one of: {', '.join(INCIDENT_URGENCIES)}; got '{urgency}'.")
        if incident_category is not None and incident_category not in INCIDENT_CATEGORIES:
            return _bad_request(
                f"incident_category must be one of: {', '.join(INCIDENT_CATEGORIES)}; got '{incident_category}'."
            )
        priority = None
        if priority_id is not None:
            priority = next((p for p in INCIDENT_PRIORITIES if p["id"] == priority_id), None)
            if priority is None:
                return _bad_request(
                    "priority_id must be one of: "
                    + ", ".join(p["id"] for p in INCIDENT_PRIORITIES)
                    + f"; got '{priority_id}'."
                )
        policy = self._policy(escalation_policy_id) if escalation_policy_id else self._policy(service.escalation_policy.id)
        if policy is None:
            return _not_found(
                f"No escalation policy with id {escalation_policy_id or service.escalation_policy.id} exists."
            )
        explicit_assignee = None
        if assignee_id is not None:
            explicit_assignee = self.config.responders.get(assignee_id)
            if explicit_assignee is None:
                return _not_found(f"Responder {assignee_id} does not exist.")

        # Resolve alert ids up-front so nothing is written before validation.
        resolved_alerts: List[Alert] = []
        for aid in alert_ids or []:
            alert = self.config.alerts.get(aid)
            if alert is None:
                return _not_found(f"No alert with id {aid} exists.")
            resolved_alerts.append(alert)

        # Idempotency: an existing incident_key returns the existing incident.
        if incident_key:
            for iid in sorted(self.config.incidents):
                existing = self.config.incidents[iid]
                if existing.incident_key == incident_key:
                    for alert in resolved_alerts:
                        alert.incident_id = existing.id
                    self._refresh_alert_counts(existing)
                    existing.updated_at = self._now()
                    return {"incident": self._incident_view(existing)}

        owner = explicit_assignee or self._resolve_level_target(policy.id, 1)
        if owner is None:
            return _bad_request(
                f"no_on_call_target: escalation policy {policy.id} has no resolvable level-1 target and no assignee_id was supplied."
            )

        now = self._now()
        provisional = priority or {"id": "P3M3", "name": "P3 - Moderate"}
        incident = Incident(
            id=self._new_object_id(),
            incident_number=self.config.incident_seq + 1,
            type="incident",
            title=title.strip(),
            body=IncidentBody(details=body_details or ""),
            status="triggered",
            urgency=urgency if urgency is not None else service.incident_urgency_rule.urgency,
            priority=PriorityRef(id=provisional["id"], summary=provisional["name"]),
            incident_category=incident_category or "unauthorized_access",
            security_incident=security_incident,
            incident_key=incident_key,
            created_at=now,
            updated_at=now,
            resolved_at=None,
            last_status_change_at=now,
            last_status_change_by=UserRef(id=owner.id, type="user_reference", summary=owner.name),
            service_id=service.id,
            business_service_id=service.business_service_id,
            escalation_policy=EscalationPolicyRef(id=policy.id, summary=policy.name),
            teams=list(service.teams),
            escalation_level=1,
            assignments=[Assignment(at=now, assignee=UserRef(id=owner.id, type="user_reference", summary=owner.name))],
            acknowledgements=[],
            alert_counts=AlertCounts(),
            is_mergeable=True,
            resolution_code=None,
            resolution_notes=None,
            detection_source=detection_source or (resolved_alerts[0].source_integration if resolved_alerts else None),
        )
        self.config.incidents[incident.id] = incident
        self.config.incident_seq = incident.incident_number
        service.last_incident_timestamp = now

        for alert in resolved_alerts:
            alert.incident_id = incident.id
        self._refresh_alert_counts(incident)

        agent = self._integration_agent(incident.detection_source)
        first_alert_id = resolved_alerts[0].id if resolved_alerts else None
        self._append_log(
            incident.id,
            "trigger_log_entry",
            agent,
            channel="api",
            previous_status=None,
            new_status="triggered",
            alert_id=first_alert_id,
        )
        self._append_log(
            incident.id,
            "assign_log_entry",
            agent,
            channel="api",
            new_status="triggered",
            escalation_level=1,
            assignee_id=owner.id,
        )
        self._append_log(
            incident.id,
            "notify_log_entry",
            _Ref.user(owner),
            channel="api",
            previous_status="triggered",
            new_status="triggered",
            escalation_level=1,
            assignee_id=owner.id,
            note=f"Notified {owner.name} via {policy.name} level 1.",
        )
        return {"incident": self._incident_view(incident)}

    # ------------------------------------------------------------------ #
    # Incident lifecycle
    # ------------------------------------------------------------------ #

    @tool
    def get_incident(self, incident_id: Optional[str] = None, include: Optional[List[str]] = None) -> dict:
        """Read one incident, optionally inlining related collections.

        Args:
            incident_id: Incident id to read.
            include: Subset of alerts, log_entries, response_actions, updates, breach_assessment, post_incident_review.

        Returns:
            Dictionary with the incident record.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        requested = include or []
        allowed = [
            "alerts",
            "log_entries",
            "response_actions",
            "updates",
            "breach_assessment",
            "post_incident_review",
        ]
        for item in requested:
            if item not in allowed:
                return _bad_request(
                    "include entries must be one of: " + ", ".join(allowed) + f"; got '{item}'."
                )
        view = self._incident_view(incident)
        if "alerts" in requested:
            alerts = [a for a in self.config.alerts.values() if a.incident_id == incident.id]
            alerts.sort(key=lambda a: (a.created_at, a.id))
            view["alerts"] = [a.model_dump() for a in alerts]
        if "log_entries" in requested:
            entries = [e for e in self.config.incident_log_entries.values() if e.incident_id == incident.id]
            entries.sort(key=lambda e: (e.created_at, e.id))
            view["log_entries"] = [e.model_dump() for e in entries]
        if "response_actions" in requested:
            actions = [a for a in self.config.response_actions.values() if a.incident_id == incident.id]
            actions.sort(key=lambda a: a.id)
            view["response_actions"] = [a.model_dump() for a in actions]
        if "updates" in requested:
            updates = [u for u in self.config.incident_updates.values() if u.incident_id == incident.id]
            updates.sort(key=lambda u: (u.created_at, u.id))
            view["updates"] = [u.model_dump() for u in updates]
        if "breach_assessment" in requested:
            assessments = [b for b in self.config.breach_assessments.values() if b.incident_id == incident.id]
            assessments.sort(key=lambda b: b.version)
            view["breach_assessment"] = [b.model_dump() for b in assessments]
        if "post_incident_review" in requested:
            reviews = [p for p in self.config.post_incident_reviews.values() if p.incident_id == incident.id]
            reviews.sort(key=lambda p: p.id)
            view["post_incident_review"] = [p.model_dump() for p in reviews]
        return {"incident": view}

    @tool
    def list_incidents(
        self,
        status: Optional[str] = None,
        urgency: Optional[str] = None,
        priority_id: Optional[str] = None,
        incident_category: Optional[str] = None,
        security_incident: Optional[bool] = None,
        service_id: Optional[str] = None,
        business_service_id: Optional[str] = None,
        created_since: Optional[str] = None,
        created_until: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List incidents matching the supplied filters.

        Args:
            status: triggered, acknowledged or resolved.
            urgency: high or low.
            priority_id: Priority reference id, e.g. P1T1.
            incident_category: Category from incident_categories.
            security_incident: Filter security versus availability incidents.
            service_id: Only incidents on this service.
            business_service_id: Only incidents affecting this capability.
            created_since: Lower bound on created_at (RFC 3339).
            created_until: Upper bound on created_at (RFC 3339).
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            List envelope of incidents.
        """
        if status is not None and status not in INCIDENT_STATUSES:
            return _bad_request(f"status must be one of: {', '.join(INCIDENT_STATUSES)}; got '{status}'.")
        if urgency is not None and urgency not in INCIDENT_URGENCIES:
            return _bad_request(f"urgency must be one of: {', '.join(INCIDENT_URGENCIES)}; got '{urgency}'.")
        if incident_category is not None and incident_category not in INCIDENT_CATEGORIES:
            return _bad_request(
                f"incident_category must be one of: {', '.join(INCIDENT_CATEGORIES)}; got '{incident_category}'."
            )
        since_dt, err = self._validate_iso(created_since, "created_since")
        if err is not None:
            return err
        until_dt, err = self._validate_iso(created_until, "created_until")
        if err is not None:
            return err
        rows = []
        for iid in sorted(self.config.incidents):
            incident = self.config.incidents[iid]
            if status is not None and incident.status != status:
                continue
            if urgency is not None and incident.urgency != urgency:
                continue
            if priority_id is not None and incident.priority.id != priority_id:
                continue
            if incident_category is not None and incident.incident_category != incident_category:
                continue
            if security_incident is not None and incident.security_incident is not security_incident:
                continue
            if service_id is not None and incident.service_id != service_id:
                continue
            if business_service_id is not None and incident.business_service_id != business_service_id:
                continue
            created = _timestamp(incident.created_at)
            if since_dt is not None and created < since_dt:
                continue
            if until_dt is not None and created > until_dt:
                continue
            rows.append(self._incident_view(incident))
        rows.sort(key=lambda i: (i["created_at"], i["incident_number"]), reverse=True)
        return self._envelope("incidents", rows, limit, offset)

    @tool
    def acknowledge_incident(self, incident_id: Optional[str] = None, acknowledger_id: Optional[str] = None) -> dict:
        """Acknowledge an incident, stopping its escalation clock.

        Args:
            incident_id: Incident to acknowledge.
            acknowledger_id: Responder acknowledging; defaults to the current assignee.

        Returns:
            Dictionary with the updated incident.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        if incident.status != "triggered":
            return _bad_request(
                f"invalid_status_transition: incident {incident.id} cannot be acknowledged because its status is "
                f"'{incident.status}'. Acknowledge requires status 'triggered'; the lifecycle is terminal once resolved."
            )
        actor = None
        if acknowledger_id is not None:
            actor = self.config.responders.get(acknowledger_id)
            if actor is None:
                return _not_found(f"Responder {acknowledger_id} does not exist.")
        if actor is None:
            if incident.assignments:
                actor = self.config.responders.get(incident.assignments[-1].assignee.id)
        if actor is None:
            return _bad_request(
                f"incident {incident.id} has no current assignee; supply acknowledger_id."
            )
        now = self._now()
        incident.status = "acknowledged"
        incident.acknowledgements = list(incident.acknowledgements) + [
            Acknowledgement(at=now, acknowledger=UserRef(id=actor.id, type="user_reference", summary=actor.name))
        ]
        incident.last_status_change_at = now
        incident.updated_at = now
        incident.last_status_change_by = UserRef(id=actor.id, type="user_reference", summary=actor.name)
        self._append_log(
            incident.id,
            "acknowledge_log_entry",
            _Ref.user(actor),
            channel="web",
            previous_status="triggered",
            new_status="acknowledged",
            escalation_level=incident.escalation_level,
            assignee_id=actor.id,
        )
        return {"incident": self._incident_view(incident)}

    @tool
    def unacknowledge_incident(self, incident_id: Optional[str] = None, responder_id: Optional[str] = None) -> dict:
        """Reverse an acknowledgement and restart the escalation clock.

        Args:
            incident_id: Incident to unacknowledge.
            responder_id: Responder performing the reversal.

        Returns:
            Dictionary with the updated incident.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        if incident.status != "acknowledged":
            return _bad_request(
                f"invalid_status_transition: incident {incident.id} is not acknowledged (status '{incident.status}'); "
                "unacknowledge_incident requires status 'acknowledged'."
            )
        actor = self._responder(responder_id)
        if responder_id is not None and actor is None:
            return _not_found(f"Responder {responder_id} does not exist.")
        if actor is None and incident.acknowledgements:
            actor = self.config.responders.get(incident.acknowledgements[-1].acknowledger.id)
        if actor is None:
            return _bad_request(f"incident {incident.id} has no acknowledger; supply responder_id.")
        now = self._now()
        incident.status = "triggered"
        incident.acknowledgements = []
        incident.last_status_change_at = now
        incident.updated_at = now
        incident.last_status_change_by = UserRef(id=actor.id, type="user_reference", summary=actor.name)
        self._append_log(
            incident.id,
            "unacknowledge_log_entry",
            _Ref.user(actor),
            channel="web",
            previous_status="acknowledged",
            new_status="triggered",
            escalation_level=incident.escalation_level,
        )
        return {"incident": self._incident_view(incident)}

    @tool
    def reassign_incident(
        self,
        incident_id: Optional[str] = None,
        assignee_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Hand an open incident to a specific responder.

        Args:
            incident_id: Incident to reassign.
            assignee_id: New owning responder.
            reason: Free-text reason recorded on the log entry.

        Returns:
            Dictionary with the updated incident.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        if incident.status == "resolved":
            return _bad_request(
                f"incident_resolved: incident {incident.id} is resolved and terminal; it cannot be reassigned."
            )
        if not assignee_id:
            return _bad_request("assignee_id is required.")
        assignee = self.config.responders.get(assignee_id)
        if assignee is None:
            return _not_found(f"Responder {assignee_id} does not exist.")
        now = self._now()
        incident.assignments = list(incident.assignments) + [
            Assignment(at=now, assignee=UserRef(id=assignee.id, type="user_reference", summary=assignee.name))
        ]
        incident.last_status_change_at = now
        incident.updated_at = now
        incident.last_status_change_by = UserRef(id=assignee.id, type="user_reference", summary=assignee.name)
        agent = _Ref.user(assignee)
        self._append_log(
            incident.id,
            "assign_log_entry",
            agent,
            channel="web",
            new_status=incident.status,
            escalation_level=incident.escalation_level,
            assignee_id=assignee.id,
        )
        self._append_log(
            incident.id,
            "reassign_log_entry",
            agent,
            channel="web",
            previous_status=incident.status,
            new_status=incident.status,
            escalation_level=incident.escalation_level,
            assignee_id=assignee.id,
            note=reason,
        )
        return {"incident": self._incident_view(incident)}

    @tool
    def escalate_incident(self, incident_id: Optional[str] = None) -> dict:
        """Escalate to the next escalation level and assign its target.

        Args:
            incident_id: Incident to escalate.

        Returns:
            Dictionary with the updated incident.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        if incident.status == "resolved":
            return _bad_request(
                f"incident_resolved: incident {incident.id} is resolved and terminal; it cannot be escalated."
            )
        policy = self._policy(incident.escalation_policy.id)
        if policy is None:
            return _not_found(f"No escalation policy with id {incident.escalation_policy.id} exists.")
        rules = policy.escalation_rules
        total_levels = policy.num_loops * len(rules)
        if not rules or incident.escalation_level >= total_levels:
            return _bad_request(
                f"escalation_exhausted: escalation is exhausted at level {incident.escalation_level} for escalation policy {policy.id}."
            )
        next_level = incident.escalation_level + 1
        target = self._resolve_level_target(policy.id, next_level)
        if target is None:
            rule = rules[(next_level - 1) % len(rules)]
            first = rule.targets[0] if rule.targets else None
            if first is not None and first.type == "user_reference":
                target = self.config.responders.get(first.id)
        if target is None:
            return _bad_request(
                f"no_on_call_target: escalation policy {policy.id} has no resolvable target for level {next_level}."
            )
        now = self._now()
        incident.escalation_level = next_level
        incident.assignments = list(incident.assignments) + [
            Assignment(at=now, assignee=UserRef(id=target.id, type="user_reference", summary=target.name))
        ]
        incident.last_status_change_at = now
        incident.updated_at = now
        incident.last_status_change_by = UserRef(id=target.id, type="user_reference", summary=target.name)
        self._append_log(
            incident.id,
            "escalate_log_entry",
            _Ref.user(target),
            channel="web",
            previous_status=incident.status,
            new_status=incident.status,
            escalation_level=next_level,
            assignee_id=target.id,
            note=f"Escalated to level {next_level} of {policy.name}.",
        )
        self._append_log(
            incident.id,
            "notify_log_entry",
            _Ref.user(target),
            channel="api",
            previous_status=incident.status,
            new_status=incident.status,
            escalation_level=next_level,
            assignee_id=target.id,
            note=f"Paged {target.name} at escalation level {next_level}.",
        )
        return {"incident": self._incident_view(incident)}

    @tool
    def add_incident_note(
        self,
        incident_id: Optional[str] = None,
        note: Optional[str] = None,
        responder_id: Optional[str] = None,
    ) -> dict:
        """Append an investigation note to an incident's timeline.

        Args:
            incident_id: Incident to annotate.
            note: Note text; required and non-empty.
            responder_id: Responder writing the note.

        Returns:
            Dictionary with the created log_entry.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        if not note or not note.strip():
            return _bad_request("add_incident_note requires a non-empty note.")
        actor = self._responder(responder_id)
        if responder_id is not None and actor is None:
            return _not_found(f"Responder {responder_id} does not exist.")
        if actor is None and incident.assignments:
            actor = self.config.responders.get(incident.assignments[-1].assignee.id)
        agent = _Ref.user(actor) if actor is not None else {"id": "P9API01", "type": "integration_reference", "summary": "Desk API"}
        entry = self._append_log(
            incident.id,
            "annotate_log_entry",
            agent,
            channel="web",
            note=note.strip(),
        )
        incident.updated_at = self._now()
        return {"log_entry": entry.model_dump()}

    @tool
    def resolve_incident(
        self,
        incident_id: Optional[str] = None,
        resolution_code: Optional[str] = None,
        resolution_notes: Optional[str] = None,
        responder_id: Optional[str] = None,
        publish_update: bool = False,
    ) -> dict:
        """Resolve an incident, resolving its alerts and optionally publishing an update.

        Args:
            incident_id: Incident to resolve.
            resolution_code: Code from resolution_codes; required.
            resolution_notes: Free-text resolution notes.
            responder_id: Responder resolving the incident.
            publish_update: Also publish a resolved customer update.

        Returns:
            Dictionary with the resolved incident.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        if incident.status == "resolved":
            return _bad_request(
                f"invalid_status_transition: incident {incident.id} is already resolved; the lifecycle is terminal."
            )
        if not resolution_code or resolution_code not in RESOLUTION_CODES:
            return _bad_request(
                "resolve_incident requires resolution_code to be one of: " + ", ".join(RESOLUTION_CODES) + "."
            )
        actor = self._responder(responder_id)
        if responder_id is not None and actor is None:
            return _not_found(f"Responder {responder_id} does not exist.")
        if actor is None and incident.assignments:
            actor = self.config.responders.get(incident.assignments[-1].assignee.id)
        now = self._now()
        previous = incident.status
        incident.status = "resolved"
        incident.resolved_at = now
        incident.updated_at = now
        incident.last_status_change_at = now
        incident.resolution_code = resolution_code
        incident.resolution_notes = resolution_notes
        if actor is not None:
            incident.last_status_change_by = UserRef(id=actor.id, type="user_reference", summary=actor.name)
        for alert in self.config.alerts.values():
            if alert.incident_id == incident.id and alert.status == "triggered":
                alert.status = "resolved"
                alert.resolved_at = now
        self._refresh_alert_counts(incident)
        agent = _Ref.user(actor) if actor is not None else {"id": "P9API01", "type": "integration_reference", "summary": "Desk API"}
        self._append_log(
            incident.id,
            "resolve_log_entry",
            agent,
            channel="web",
            previous_status=previous,
            new_status="resolved",
            escalation_level=incident.escalation_level,
            note=resolution_code,
        )
        update_payload = None
        if publish_update:
            bs = self.config.business_services.get(incident.business_service_id)
            components = []
            still_implicated = any(
                other.id != incident.id
                and other.business_service_id == incident.business_service_id
                and other.status != "resolved"
                for other in self.config.incidents.values()
            )
            if bs is not None and bs.customer_facing and not still_implicated:
                components = [
                    AffectedComponent(
                        component_name=bs.component_name,
                        old_status=bs.status,
                        new_status="operational",
                    )
                ]
                if bs.status != "operational":
                    bs.status = "operational"
                    bs.status_updated_at = now
                    bs.status_updated_by_incident_id = incident.id
            subscribers = 0
            if bs is not None and bs.customer_facing:
                subscribers = bs.subscriber_count
            update = IncidentUpdate(
                id=self._update_id(),
                incident_id=incident.id,
                status="resolved",
                body=f"Incident {incident.incident_number} has been resolved ({resolution_code}).",
                created_at=now,
                display_at=now,
                deliver_notifications=True,
                notified_subscriber_count=subscribers,
                affected_components=components,
            )
            self.config.incident_updates[update.id] = update
            update_payload = update.model_dump()
        view = self._incident_view(incident)
        service = self.config.services.get(incident.service_id)
        business_day_days = self.config.desk_profile.business_day_definitions.post_incident_review
        resolved_dt = _timestamp(now)
        view["post_incident_review_due_at"] = _fmt_ts(
            _add_business_days(resolved_dt, business_day_days, self._holidays())
        )
        if service is not None:
            view["service"] = _Ref.service(service)
        if update_payload is not None:
            view["published_update"] = update_payload
        return {"incident": view}

    @tool
    def list_incident_log_entries(
        self,
        incident_id: Optional[str] = None,
        type: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List the append-only log entries of an incident, ascending.

        Args:
            incident_id: Incident whose timeline to read.
            type: Log entry type filter, e.g. escalate_log_entry.
            since: Lower bound on created_at (RFC 3339).
            until: Upper bound on created_at (RFC 3339).
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            List envelope of log_entries.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        if incident_id not in self.config.incidents:
            return _not_found(f"No incident with id {incident_id} exists.")
        if type is not None and type not in LOG_ENTRY_TYPES:
            return _bad_request(f"type must be one of: {', '.join(LOG_ENTRY_TYPES)}; got '{type}'.")
        since_dt, err = self._validate_iso(since, "since")
        if err is not None:
            return err
        until_dt, err = self._validate_iso(until, "until")
        if err is not None:
            return err
        rows = []
        entries = [e for e in self.config.incident_log_entries.values() if e.incident_id == incident_id]
        entries.sort(key=lambda e: (e.created_at, e.id))
        for entry in entries:
            if type is not None and entry.type != type:
                continue
            created = _timestamp(entry.created_at)
            if since_dt is not None and created < since_dt:
                continue
            if until_dt is not None and created > until_dt:
                continue
            rows.append(entry.model_dump())
        return self._envelope("log_entries", rows, limit, offset)

    # ------------------------------------------------------------------ #
    # Response actions
    # ------------------------------------------------------------------ #

    @tool
    def record_response_action(
        self,
        incident_id: Optional[str] = None,
        action_id: Optional[str] = None,
        action_type: Optional[str] = None,
        phase: Optional[str] = None,
        target: Optional[str] = None,
        asset_id: Optional[str] = None,
        status: Optional[str] = None,
        notes: Optional[str] = None,
        responder_id: Optional[str] = None,
    ) -> dict:
        """Plan, execute, fail or revert a containment, eradication or recovery action.

        Args:
            incident_id: Incident the action belongs to.
            action_id: Existing action id to transition; omit to create.
            action_type: Type from response_action_types; required on create.
            phase: containment, eradication or recovery; required on create.
            target: Hostname, IP, domain, account UPN or mailbox; required on create.
            asset_id: Information asset acted on.
            status: planned, executed, failed or reverted.
            notes: Operator notes.
            responder_id: Responder requesting the action.

        Returns:
            Dictionary with the response_action record.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        now = self._now()

        if action_id:
            action = self.config.response_actions.get(action_id)
            if action is None or action.incident_id != incident_id:
                return _not_found(f"No response action with id {action_id} exists on incident {incident_id}.")
            desired = status or "executed"
            if desired not in ACTION_STATUSES:
                return _bad_request(
                    f"status must be one of: {', '.join(ACTION_STATUSES)}; got '{desired}'."
                )
            allowed_transitions = {
                "planned": ["executed", "failed"],
                "executed": ["reverted"],
                "failed": [],
                "reverted": [],
            }
            if desired != action.status and desired not in allowed_transitions.get(action.status, []):
                return _bad_request(
                    f"invalid_action_transition: response action {action.id} is '{action.status}' and cannot move to "
                    f"'{desired}'. Permitted from '{action.status}': "
                    + (", ".join(allowed_transitions.get(action.status, [])) or "none")
                    + "."
                )
            if desired == "executed":
                action.status = "executed"
                actor = self._responder(responder_id) or self._responder(action.requested_by_responder_id)
                action.executed_by = actor.id if actor is not None else "automation"
                action.executed_at = now
            elif desired == "failed":
                action.status = "failed"
                if notes:
                    action.notes = notes
            elif desired == "reverted":
                action.status = "reverted"
                action.reverted_at = now
                action.revert_reason = notes or "reverted by operator"
            if notes and desired != "failed":
                action.notes = notes
            return {"response_action": action.model_dump()}

        if incident.status == "resolved":
            return _bad_request(
                f"incident_resolved: incident {incident.id} is resolved; no new response actions may be recorded."
            )
        if not action_type:
            return _bad_request("record_response_action requires action_type when creating an action.")
        if action_type not in ACTION_PHASE_BY_TYPE:
            return _bad_request(
                "action_type must be one of: " + ", ".join(RESPONSE_ACTION_TYPES) + f"; got '{action_type}'."
            )
        if not phase:
            return _bad_request("record_response_action requires phase when creating an action.")
        if phase not in ACTION_PHASES:
            return _bad_request(f"phase must be one of: {', '.join(ACTION_PHASES)}; got '{phase}'.")
        permitted_phase = ACTION_PHASE_BY_TYPE[action_type]
        if permitted_phase != phase:
            return _bad_request(
                f"action_type '{action_type}' permits phase '{permitted_phase}', not '{phase}'."
            )
        if not target or not target.strip():
            return _bad_request("record_response_action requires a non-empty target when creating an action.")
        if asset_id is not None and asset_id not in self.config.information_assets:
            return _not_found(f"No information asset with id {asset_id} exists.")
        desired_status = status or "executed"
        if desired_status not in ACTION_STATUSES:
            return _bad_request(f"status must be one of: {', '.join(ACTION_STATUSES)}; got '{desired_status}'.")
        if phase == "recovery":
            has_containment = any(
                a.incident_id == incident.id and a.phase == "containment" and a.status == "executed"
                for a in self.config.response_actions.values()
            )
            if not has_containment:
                return _bad_request(
                    f"recovery_not_permitted: no executed containment action exists on incident {incident.id}; "
                    "recovery actions are not permitted yet."
                )
        requester = self._responder(responder_id)
        if responder_id is not None and requester is None:
            return _not_found(f"Responder {responder_id} does not exist.")
        actor_id = requester.id if requester is not None else incident.last_status_change_by.id
        action = ResponseAction(
            id=self._ra_id(),
            incident_id=incident.id,
            asset_id=asset_id,
            target=target.strip(),
            action_type=action_type,
            phase=phase,
            status=desired_status,
            requested_by_responder_id=actor_id,
            executed_by=actor_id if desired_status == "executed" else None,
            executed_at=now if desired_status == "executed" else None,
            notes=notes,
        )
        self.config.response_actions[action.id] = action
        return {"response_action": action.model_dump()}

    # ------------------------------------------------------------------ #
    # Customer communication
    # ------------------------------------------------------------------ #

    @tool
    def create_incident_update(
        self,
        incident_id: Optional[str] = None,
        status: Optional[str] = None,
        body: Optional[str] = None,
        affected_components: Optional[List[dict]] = None,
        deliver_notifications: bool = True,
        display_at: Optional[str] = None,
    ) -> dict:
        """Publish a customer-facing status-page update and move component statuses.

        Args:
            incident_id: Incident the update describes.
            status: investigating, identified, monitoring, verified or resolved; required.
            body: Customer-facing narrative; required.
            affected_components: Entries of {component_name, new_status} or {business_service_id, new_status}.
            deliver_notifications: Whether subscribers are notified.
            display_at: Back/post-dated publication time (RFC 3339).

        Returns:
            Dictionary with the created incident_update.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        if not status:
            return _bad_request(f"status is required and must be one of: {', '.join(PUBLIC_UPDATE_STATUSES)}.")
        if status not in PUBLIC_UPDATE_STATUSES:
            return _bad_request(
                f"status must be one of: {', '.join(PUBLIC_UPDATE_STATUSES)}; got '{status}'."
            )
        if not body or not body.strip():
            return _bad_request("create_incident_update requires a non-empty body.")
        display_dt, err = self._validate_iso(display_at, "display_at")
        if err is not None:
            return err
        existing = self._update_statuses_by_incident(incident.id)
        if existing:
            current_rank = UPDATE_STATUS_ORDER[existing[-1]]
            if UPDATE_STATUS_ORDER[status] < current_rank:
                return _bad_request(
                    f"status_regression_not_allowed: update status '{status}' would regress incident {incident.id} "
                    f"below its current update status '{existing[-1]}'."
                )
        if status == "resolved" and incident.status != "resolved":
            return _bad_request(
                f"a 'resolved' update requires incident {incident.id} to be resolved; its status is '{incident.status}'."
            )
        # Validate every component transition before the first write.
        planned = []
        for entry in affected_components or []:
            if not isinstance(entry, dict):
                return _bad_request(
                    "Each affected_components entry must be an object with 'new_status' plus either 'component_name' or 'business_service_id'."
                )
            new_status = entry.get("new_status")
            if new_status is None or new_status not in COMPONENT_STATUSES:
                return _bad_request(
                    f"invalid_component_status: new_status must be one of: {', '.join(COMPONENT_STATUSES)}; "
                    f"got '{new_status}'."
                )
            component_name = entry.get("component_name")
            business_service_id = entry.get("business_service_id")
            bs = None
            if component_name is not None:
                for candidate in sorted(self.config.business_services):
                    if self.config.business_services[candidate].component_name == component_name:
                        bs = self.config.business_services[candidate]
                        break
            elif business_service_id is not None:
                bs = self.config.business_services.get(business_service_id)
            else:
                return _bad_request(
                    "Each affected_components entry requires either component_name or business_service_id."
                )
            if bs is None:
                label = component_name if component_name is not None else business_service_id
                return _not_found(f"component_not_found: no business service publishes component '{label}'.")
            if not bs.customer_facing:
                return _bad_request(
                    f"component_not_found: business service {bs.id} is not customer-facing and cannot be published."
                )
            if new_status == "operational":
                blocking = [
                    other.id
                    for other in sorted(self.config.incidents.values(), key=lambda i: i.id)
                    if other.business_service_id == bs.id and other.status != "resolved"
                ]
                if blocking:
                    return _bad_request(
                        f"component_still_implicated: business service {bs.id} is still referenced by unresolved "
                        f"incident(s) {', '.join(blocking)}; it can only be published as 'operational' once every "
                        "referencing incident is resolved."
                    )
            planned.append((bs, new_status))

        now = self._now()
        applied = []
        subscribers = 0
        seen = []
        for bs, new_status in planned:
            applied.append(
                AffectedComponent(component_name=bs.component_name, old_status=bs.status, new_status=new_status)
            )
            bs.status = new_status
            bs.status_updated_at = now
            bs.status_updated_by_incident_id = incident.id
            if bs.id not in seen:
                seen.append(bs.id)
                subscribers += bs.subscriber_count
        update = IncidentUpdate(
            id=self._update_id(),
            incident_id=incident.id,
            status=status,
            body=body.strip(),
            created_at=now,
            display_at=_fmt_ts(display_dt) if display_dt is not None else now,
            deliver_notifications=deliver_notifications,
            notified_subscriber_count=subscribers if deliver_notifications else 0,
            affected_components=applied,
        )
        self.config.incident_updates[update.id] = update
        incident.updated_at = now
        return {"incident_update": update.model_dump()}

    # ------------------------------------------------------------------ #
    # Privacy / breach notification
    # ------------------------------------------------------------------ #

    def _obligation_rule(self, code: str) -> Optional[dict]:
        for entry in REGULATORY_CLOCK_CATALOG:
            if entry["code"] == code:
                return entry
        return None

    def _build_obligations(self, assessment: BreachAssessment, incident: Incident) -> List[Obligation]:
        """Compute the obligation ledger from the regulatory clock catalog."""
        profile = self.config.desk_profile
        obligations: List[Obligation] = []
        counter = {"n": 0}

        def add(
            code: str,
            recipient_name: str,
            jurisdiction: Optional[str],
            due_at: str,
            threshold: Optional[str],
            clock_description: Optional[str] = None,
            recipient_type: Optional[str] = None,
        ) -> None:
            rule = self._obligation_rule(code) or {}
            counter["n"] += 1
            obligations.append(
                Obligation(
                    obligation_id=f"OB-{counter['n']}",
                    code=code,
                    recipient_type=recipient_type or rule.get("recipient_type", "business_partner"),
                    recipient_name=recipient_name,
                    jurisdiction=jurisdiction,
                    legal_basis=rule.get("legal_basis", ""),
                    clock_description=clock_description or rule.get("clock", ""),
                    due_at=due_at,
                    threshold_applied=threshold,
                    status="pending",
                    notification_id=None,
                )
            )

        awareness = _timestamp(incident.created_at)
        cats = list(assessment.data_categories)
        seats = dict(assessment.individual_count_by_jurisdiction)
        jurisdictions = list(assessment.jurisdictions)
        has_personal = bool(
            {"personal_data", "special_category_personal_data", "phi", "cardholder_data"} & set(cats)
        )
        has_phi = "phi" in cats
        has_card = "cardholder_data" in cats
        eu_present = any(j == "EU" or j.startswith("EU") for j in jurisdictions)

        encrypted_assets = bool(assessment.asset_ids) and all(
            (self.config.information_assets[aid].encryption_at_rest in ("aes_256", "kms_managed"))
            for aid in assessment.asset_ids
            if aid in self.config.information_assets
        ) and all(
            not self.config.information_assets[aid].encryption_keys_compromised
            for aid in assessment.asset_ids
            if aid in self.config.information_assets
        )
        safe_harbour = not assessment.encryption_keys_compromised and (
            encrypted_assets or assessment.encryption_at_rest_applied
        )

        # 2. GDPR / EU — no encryption safe harbour.
        if has_personal and eu_present:
            add(
                "gdpr_art33",
                profile.supervisory_authority.name,
                "EU",
                _fmt_ts(awareness + timedelta(hours=72)),
                None,
            )
            if assessment.risk_of_harm in ("medium", "high"):
                eu_count = seats.get("EU")
                label = f"{eu_count} EU data subjects" if eu_count is not None else "EU data subjects"
                add(
                    "gdpr_art34",
                    label,
                    "EU",
                    _fmt_ts(awareness + timedelta(hours=72)),
                    None,
                )

        # 3. HIPAA.
        if has_phi and profile.hipaa_covered_entity:
            if not safe_harbour:
                add(
                    "hipaa_individual",
                    f"{assessment.affected_individual_count:,} affected individuals",
                    "US",
                    _fmt_ts(awareness + timedelta(days=60)),
                    None,
                )
            if assessment.affected_individual_count >= 500:
                add(
                    "hipaa_hhs_500plus",
                    "U.S. Department of Health and Human Services, Office for Civil Rights",
                    "US",
                    _fmt_ts(awareness + timedelta(days=60)),
                    "affected individuals >= 500",
                )
                media_states = [
                    code
                    for code, count in sorted(seats.items())
                    if code.startswith("US-") and count >= 500
                ]
                if media_states:
                    label = ", ".join(code.replace("US-", "") for code in media_states)
                    add(
                        "hipaa_media",
                        f"Prominent media outlets serving {label}",
                        ",".join(media_states),
                        _fmt_ts(awareness + timedelta(days=60)),
                        "; ".join(f"{code} {seats[code]} >= 500" for code in media_states),
                    )
            else:
                awareness_dt = awareness
                annual_year = awareness_dt.year + 1
                annual_due = datetime(annual_year, 3, 1, tzinfo=timezone.utc)
                add(
                    "hipaa_hhs_under500_annual",
                    "U.S. Department of Health and Human Services, Office for Civil Rights",
                    "US",
                    _fmt_ts(annual_due),
                    "affected individuals < 500",
                    clock_description=f"annual log, by 1 March {annual_year}",
                )

        # 4. SEC.
        if profile.sec_registrant and assessment.materiality_determined:
            base = _parse_ts(assessment.materiality_determined_at or incident.created_at)
            base = base if base is not None else awareness
            days = profile.business_day_definitions.sec_materiality_disclosure
            add(
                "sec_8k_item105",
                "U.S. Securities and Exchange Commission",
                "US",
                _fmt_ts(_add_business_days(base, days, self._holidays())),
                "materiality determined",
                clock_description=f"{days} business days after materiality determination",
            )

        # 5. CIRCIA.
        if profile.circia_covered_entity:
            if assessment.unauthorized_access_confirmed:
                add(
                    "circia_covered_incident",
                    "CISA / CIRCIA Incident Reporting",
                    "US",
                    _fmt_ts(awareness + timedelta(hours=72)),
                    None,
                )
            if assessment.ransom_paid:
                base = _parse_ts(assessment.ransom_paid_at or incident.created_at)
                base = base if base is not None else awareness
                add(
                    "circia_ransom_payment",
                    "CISA / CIRCIA Incident Reporting",
                    "US",
                    _fmt_ts(base + timedelta(hours=24)),
                    None,
                )

        # 6. PCI.
        if has_card:
            add(
                "pci_network",
                "Acquiring bank and card networks",
                "global",
                _fmt_ts(awareness + timedelta(hours=24)),
                "cardholder data in scope",
            )

        # 7. US states.
        state_rules = {
            "US-CA": ("ca_ag", "California Attorney General", 500, ">", 30),
            "US-NY": ("ny_ag_dos", "New York Attorney General, Department of State and State Police", 5000, ">", 30),
            "US-MA": ("ma_ag_ocabr", "Massachusetts Attorney General, Office of Consumer Affairs and Business Regulation", 0, ">=", 30),
            "US-IL": ("il_ag", "Illinois Attorney General", 500, ">", 30),
            "US-TX": ("tx_ag", "Texas Attorney General", 0, ">=", 60),
            "US-FL": ("fl_ag", "Florida Department of Legal Affairs", 500, ">=", 30),
            "US-CO": ("co_ag", "Colorado Attorney General", 500, ">=", 30),
            "US-WA": ("wa_ag", "Washington State Attorney General", 500, ">=", 30),
        }
        for code in sorted(seats):
            if code not in state_rules:
                continue
            obligation_code, name, threshold, comparison, window_days = state_rules[code]
            count = seats[code]
            applies = (count > threshold) if comparison == ">" else (count >= threshold)
            if threshold > 0 and not applies:
                continue
            add(
                obligation_code,
                name,
                code,
                _fmt_ts(awareness + timedelta(days=window_days)),
                f"{code} {count} {comparison} {threshold}" if threshold > 0 else f"{code} {count} residents",
            )
            if not safe_harbour:
                individual_codes = {
                    "US-CA": "ca_individual",
                }
                if code in individual_codes:
                    add(
                        individual_codes[code],
                        f"{count} {code} residents",
                        code,
                        _fmt_ts(awareness + timedelta(days=window_days)),
                        None,
                    )

        # 8. Always-on desk obligations.
        if has_personal or has_phi or has_card:
            insurance = profile.cyber_insurance
            add(
                "cyber_insurer",
                f"{insurance.carrier} ({insurance.policy_number})",
                None,
                _fmt_ts(awareness + timedelta(hours=insurance.notification_window_hours)),
                None,
            )
            add(
                "law_enforcement",
                "FBI IC3 / local field office",
                "US",
                _fmt_ts(awareness + timedelta(hours=24)),
                None,
            )
        return obligations

    @tool
    def run_breach_assessment(
        self,
        incident_id: Optional[str] = None,
        asset_ids: Optional[List[str]] = None,
        data_categories: Optional[List[str]] = None,
        risk_of_harm: Optional[str] = None,
        unauthorized_access_confirmed: bool = False,
        affected_individual_count: Optional[int] = None,
        individual_count_by_jurisdiction: Optional[dict] = None,
        jurisdictions: Optional[List[str]] = None,
        encryption_at_rest_applied: bool = False,
        encryption_keys_compromised: bool = False,
        ransom_paid: bool = False,
        ransom_paid_at: Optional[str] = None,
        materiality_determined: bool = False,
        materiality_determined_at: Optional[str] = None,
        assessed_by_responder_id: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Turn an incident and its data scope into a dated obligation set.

        Args:
            incident_id: Security incident assessed; required.
            asset_ids: In-scope information asset ids; required.
            data_categories: Data classes in scope; required, subset of the assets' classifications.
            risk_of_harm: none, low, medium or high; required.
            unauthorized_access_confirmed: Gates the CIRCIA covered-incident obligation.
            affected_individual_count: Total individuals affected; drives the HIPAA 500 threshold.
            individual_count_by_jurisdiction: Jurisdiction code to resident count mapping.
            jurisdictions: Explicit jurisdiction codes, unioned with the assets' keys.
            encryption_at_rest_applied: Safe-harbour input.
            encryption_keys_compromised: Safe-harbour input.
            ransom_paid: Gates the CIRCIA 24-hour ransom-payment obligation.
            ransom_paid_at: Payment time that starts the 24-hour clock (RFC 3339).
            materiality_determined: Gates the SEC 8-K obligation.
            materiality_determined_at: Time that starts the 4-business-day SEC clock (RFC 3339).
            assessed_by_responder_id: Responder running the assessment.
            notes: Assessor narrative.

        Returns:
            Dictionary with the created breach_assessment.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        if not incident.security_incident:
            return _bad_request(
                f"not_a_security_incident: incident {incident.id} is an availability incident and cannot be breach-assessed."
            )
        if not asset_ids:
            return _bad_request("run_breach_assessment requires a non-empty asset_ids list.")
        if not data_categories:
            return _bad_request("run_breach_assessment requires a non-empty data_categories list.")
        if risk_of_harm not in RISK_OF_HARM_LEVELS:
            return _bad_request(
                f"risk_of_harm must be one of: {', '.join(RISK_OF_HARM_LEVELS)}; got '{risk_of_harm}'."
            )
        unknown_categories = [c for c in data_categories if c not in DATA_CLASSIFICATIONS]
        if unknown_categories:
            return _bad_request(
                "data_categories must be drawn from: "
                + ", ".join(DATA_CLASSIFICATIONS)
                + f"; unknown: {', '.join(unknown_categories)}."
            )
        assets = []
        for aid in asset_ids:
            asset = self.config.information_assets.get(aid)
            if asset is None:
                return _not_found(f"asset_not_found: no information asset with id {aid} exists.")
            assets.append(asset)
        available: List[str] = []
        for asset in assets:
            for cat in asset.data_classifications:
                if cat not in available:
                    available.append(cat)
        missing = [c for c in data_categories if c not in available]
        if missing:
            return _bad_request(
                "data_category_not_present_on_assets: data categories "
                + ", ".join(missing)
                + " are not present on any of the supplied assets (available: "
                + ", ".join(sorted(available))
                + ")."
            )
        if affected_individual_count is not None:
            if not isinstance(affected_individual_count, int) or affected_individual_count < 0:
                return _bad_request("affected_individual_count must be a non-negative integer.")
        if individual_count_by_jurisdiction is not None:
            if not isinstance(individual_count_by_jurisdiction, dict):
                return _bad_request("individual_count_by_jurisdiction must be an object mapping jurisdiction code to count.")
            for key, value in individual_count_by_jurisdiction.items():
                if not isinstance(key, str) or not isinstance(value, int) or isinstance(value, bool) or value < 0:
                    return _bad_request(
                        f"individual_count_by_jurisdiction entries must map string jurisdiction codes to non-negative integers; got '{key}': {value!r}."
                    )
        ransom_dt, err = self._validate_iso(ransom_paid_at, "ransom_paid_at")
        if err is not None:
            return err
        materiality_dt, err = self._validate_iso(materiality_determined_at, "materiality_determined_at")
        if err is not None:
            return err
        if ransom_paid and ransom_paid_at is None:
            return _bad_request("ransom_paid_at is required when ransom_paid is true.")
        if materiality_determined and materiality_determined_at is None:
            return _bad_request("materiality_determined_at is required when materiality_determined is true.")
        assessor = self._responder(assessed_by_responder_id)
        if assessed_by_responder_id is not None and assessor is None:
            return _not_found(f"Responder {assessed_by_responder_id} does not exist.")

        previous_versions = [
            b for b in self.config.breach_assessments.values() if b.incident_id == incident.id
        ]
        previous_versions.sort(key=lambda b: b.version)
        for prior in previous_versions:
            if prior.status == "pending_notifications":
                return _bad_request(
                    f"assessment_already_open: breach assessment {prior.id} (version {prior.version}) for incident "
                    f"{incident.id} still has pending obligations."
                )
        next_version = (previous_versions[-1].version + 1) if previous_versions else 1

        # Obligations already realised on an earlier version are carried forward, never re-issued.
        notified_by_code: Dict[str, Obligation] = {}
        for prior in previous_versions:
            for prior_obligation in prior.obligations:
                if prior_obligation.status != "notified" or not prior_obligation.notification_id:
                    continue
                if prior_obligation.notification_id not in self.config.privacy_notifications:
                    continue
                notified_by_code[prior_obligation.code] = prior_obligation

        seats: Dict[str, int] = {}
        for asset in assets:
            for code, count in asset.individual_count_by_jurisdiction.items():
                seats[code] = seats.get(code, 0) + count
        if individual_count_by_jurisdiction:
            for code, count in individual_count_by_jurisdiction.items():
                seats[code] = count
        total = affected_individual_count if affected_individual_count is not None else sum(seats.values())

        jurisdiction_set: List[str] = []
        for code in list(jurisdictions or []) + sorted(seats):
            if code and code not in jurisdiction_set:
                jurisdiction_set.append(code)

        assessment = BreachAssessment(
            id=self._ba_id(),
            incident_id=incident.id,
            version=next_version,
            created_at=self._now(),
            assessed_by_responder_id=(assessor.id if assessor is not None else self.config.desk_profile.privacy_officer.responder_id),
            status="pending_notifications",
            determination="not_a_breach",
            asset_ids=list(asset_ids),
            data_categories=list(data_categories),
            affected_individual_count=total,
            individual_count_by_jurisdiction=seats,
            risk_of_harm=risk_of_harm,
            unauthorized_access_confirmed=unauthorized_access_confirmed,
            encryption_at_rest_applied=encryption_at_rest_applied,
            encryption_keys_compromised=encryption_keys_compromised,
            ransom_paid=ransom_paid,
            ransom_paid_at=_fmt_ts(ransom_dt) if ransom_dt is not None else None,
            materiality_determined=materiality_determined,
            materiality_determined_at=_fmt_ts(materiality_dt) if materiality_dt is not None else None,
            jurisdictions=jurisdiction_set,
            obligations=[],
            notes=notes,
        )

        reportable = bool(
            {"personal_data", "special_category_personal_data", "phi", "cardholder_data"}
            & set(data_categories)
        )
        if not reportable:
            assessment.status = "not_a_breach"
            assessment.determination = "not_a_breach"
            assessment.obligations = []
        else:
            ledger: List[Obligation] = []
            covered_codes: List[str] = []
            for obligation in self._build_obligations(assessment, incident):
                carried = notified_by_code.get(obligation.code)
                if carried is not None:
                    # Already filed on an earlier version: carry it forward as notified
                    # instead of re-issuing the same obligation as pending.
                    ledger.append(carried.model_copy(deep=True))
                else:
                    ledger.append(obligation)
                covered_codes.append(obligation.code)
            for code in sorted(notified_by_code):
                if code in covered_codes:
                    continue
                ledger.append(notified_by_code[code].model_copy(deep=True))
            for index, obligation in enumerate(ledger, start=1):
                obligation.obligation_id = f"OB-{index}"
            if not ledger:
                assessment.status = "not_a_breach"
                assessment.determination = "not_a_breach"
            else:
                assessment.obligations = ledger
                if all(o.status == "notified" for o in ledger):
                    assessment.status = "complete"
                else:
                    assessment.status = "pending_notifications"
                has_dpa = any(o.recipient_type in ("supervisory_authority", "hhs_ocr", "state_attorney_general", "cisa_csirt", "securities_regulator", "card_network") for o in ledger)
                has_individuals = any(o.recipient_type == "affected_individual" for o in ledger)
                if has_dpa and has_individuals:
                    assessment.determination = "reportable_both"
                elif has_dpa:
                    assessment.determination = "reportable_dpa"
                else:
                    assessment.determination = "reportable_individuals"

        self.config.breach_assessments[assessment.id] = assessment
        for asset in assets:
            asset.last_assessed_at = self._now()
        return {"breach_assessment": assessment.model_dump()}

    @tool
    def get_breach_assessment(
        self,
        breach_assessment_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        version: Optional[str] = None,
    ) -> dict:
        """Read a breach assessment's determination and obligation ledger.

        Args:
            breach_assessment_id: Assessment id to read.
            incident_id: Read the assessment for this incident.
            version: Specific version when resolving by incident_id.

        Returns:
            Dictionary with the breach_assessment record.
        """
        assessment = None
        if breach_assessment_id:
            assessment = self.config.breach_assessments.get(breach_assessment_id)
            if assessment is None:
                return _not_found(f"No breach assessment with id {breach_assessment_id} exists.")
        elif incident_id:
            if incident_id not in self.config.incidents:
                return _not_found(f"No incident with id {incident_id} exists.")
            candidates = [b for b in self.config.breach_assessments.values() if b.incident_id == incident_id]
            candidates.sort(key=lambda b: b.version)
            if not candidates:
                return _not_found(f"No breach assessment exists for incident {incident_id}.")
            if version is not None:
                try:
                    wanted = int(version)
                except (TypeError, ValueError):
                    return _bad_request(f"version must be an integer; got '{version}'.")
                matching = [b for b in candidates if b.version == wanted]
                if not matching:
                    return _not_found(
                        f"No breach assessment version {wanted} exists for incident {incident_id}."
                    )
                assessment = matching[0]
            else:
                assessment = candidates[-1]
        else:
            return _bad_request("Provide either breach_assessment_id or incident_id.")
        return {"breach_assessment": assessment.model_dump()}

    @tool
    def submit_privacy_notification(
        self,
        breach_assessment_id: Optional[str] = None,
        obligation_id: Optional[str] = None,
        method: Optional[str] = None,
        summary: Optional[str] = None,
        submitted_by_responder_id: Optional[str] = None,
        attach_reference: Optional[str] = None,
    ) -> dict:
        """File one obligation with its recipient and record whether it was on time.

        Args:
            breach_assessment_id: Assessment owning the obligation; required.
            obligation_id: Obligation id to realise; required.
            method: regulator_portal, email, written_letter, web_form, mass_mail or phone; required.
            summary: Notification narrative; required.
            submitted_by_responder_id: Responder filing the notification.
            attach_reference: Recipient reference or claim id to record.

        Returns:
            Dictionary with the privacy_notification record.
        """
        if not breach_assessment_id:
            return _bad_request("breach_assessment_id is required.")
        assessment = self.config.breach_assessments.get(breach_assessment_id)
        if assessment is None:
            return _not_found(f"No breach assessment with id {breach_assessment_id} exists.")
        if not obligation_id:
            return _bad_request("obligation_id is required.")
        obligation = next((o for o in assessment.obligations if o.obligation_id == obligation_id), None)
        if obligation is None:
            return _not_found(
                f"No obligation with id {obligation_id} exists on breach assessment {assessment.id}."
            )
        if not method or method not in NOTIFICATION_METHODS:
            return _bad_request(
                "method must be one of: " + ", ".join(NOTIFICATION_METHODS) + f"; got '{method}'."
            )
        permitted = PERMITTED_METHODS_BY_RECIPIENT.get(obligation.recipient_type, NOTIFICATION_METHODS)
        if method not in permitted:
            return _bad_request(
                f"method_not_permitted_for_recipient: '{method}' is not permitted for recipient type "
                f"'{obligation.recipient_type}'. Permitted methods: " + ", ".join(permitted) + "."
            )
        if not summary or not summary.strip():
            return _bad_request("summary is required and must be non-empty.")
        if submitted_by_responder_id is not None and self.config.responders.get(submitted_by_responder_id) is None:
            return _not_found(f"Responder {submitted_by_responder_id} does not exist.")

        existing = None
        if obligation.notification_id:
            existing = self.config.privacy_notifications.get(obligation.notification_id)
        if existing is not None:
            if existing.status == "information_requested":
                existing.status = "sent"
                existing.response_notes = summary.strip()
                if attach_reference:
                    existing.reference_number = attach_reference
                return {"privacy_notification": existing.model_dump()}
            return _bad_request(
                f"obligation_already_notified: obligation {obligation_id} on assessment {assessment.id} is already "
                f"realised by notification {existing.id} in status '{existing.status}'."
            )

        now = self._now()
        due = _timestamp(obligation.due_at)
        current = _timestamp(now)
        delta = int((current - due).total_seconds())
        late = delta > 0
        late_by = delta if late else 0
        notification = PrivacyNotification(
            id=self._pn_id(),
            breach_assessment_id=assessment.id,
            incident_id=assessment.incident_id,
            obligation_id=obligation.obligation_id,
            recipient_type=obligation.recipient_type,
            recipient_name=obligation.recipient_name,
            jurisdiction=obligation.jurisdiction,
            legal_basis=obligation.legal_basis,
            due_at=obligation.due_at,
            clock_description=obligation.clock_description,
            status="sent",
            sent_at=now,
            acknowledged_at=None,
            late=late,
            late_by_seconds=late_by,
            method=method,
            reference_number=attach_reference,
            summary=summary.strip(),
            follow_up_due_at=None,
            response_notes=None,
        )
        self.config.privacy_notifications[notification.id] = notification
        obligation.status = "notified"
        obligation.notification_id = notification.id
        if all(o.status == "notified" for o in assessment.obligations):
            assessment.status = "complete"
        return {"privacy_notification": notification.model_dump()}

    @tool
    def list_privacy_notifications(
        self,
        breach_assessment_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        status: Optional[str] = None,
        recipient_type: Optional[str] = None,
        jurisdiction: Optional[str] = None,
        due_before: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List privacy notifications sorted by due time.

        Args:
            breach_assessment_id: Only notifications from this assessment.
            incident_id: Only notifications for this incident.
            status: pending, sent, acknowledged or information_requested.
            recipient_type: Filter by recipient type, e.g. hhs_ocr.
            jurisdiction: Filter by jurisdiction code.
            due_before: Only notifications due at or before this time (RFC 3339).
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            List envelope of privacy_notifications.
        """
        if status is not None and status not in NOTIFICATION_STATUSES:
            return _bad_request(f"status must be one of: {', '.join(NOTIFICATION_STATUSES)}; got '{status}'.")
        if recipient_type is not None and recipient_type not in NOTIFICATION_RECIPIENT_TYPES:
            return _bad_request(
                f"recipient_type must be one of: {', '.join(NOTIFICATION_RECIPIENT_TYPES)}; got '{recipient_type}'."
            )
        due_dt, err = self._validate_iso(due_before, "due_before")
        if err is not None:
            return err
        rows = []
        notifications = list(self.config.privacy_notifications.values())
        notifications.sort(key=lambda n: (n.due_at, n.id))
        for note in notifications:
            if breach_assessment_id is not None and note.breach_assessment_id != breach_assessment_id:
                continue
            if incident_id is not None and note.incident_id != incident_id:
                continue
            if status is not None and note.status != status:
                continue
            if recipient_type is not None and note.recipient_type != recipient_type:
                continue
            if jurisdiction is not None and note.jurisdiction != jurisdiction:
                continue
            if due_dt is not None and _timestamp(note.due_at) > due_dt:
                continue
            rows.append(note.model_dump())
        return self._envelope("privacy_notifications", rows, limit, offset)

    # ------------------------------------------------------------------ #
    # Post-incident & audit
    # ------------------------------------------------------------------ #

    @tool
    def create_post_incident_review(
        self,
        incident_id: Optional[str] = None,
        facilitator_responder_id: Optional[str] = None,
        scheduled_for: Optional[str] = None,
    ) -> dict:
        """Open the mandatory post-incident review for a resolved incident.

        Args:
            incident_id: Resolved incident under review; required.
            facilitator_responder_id: Responder facilitating the review.
            scheduled_for: Planned review meeting time (RFC 3339).

        Returns:
            Dictionary with the created post_incident_review.
        """
        if not incident_id:
            return _bad_request("incident_id is required.")
        incident = self.config.incidents.get(incident_id)
        if incident is None:
            return _not_found(f"No incident with id {incident_id} exists.")
        if incident.status != "resolved" or not incident.resolved_at:
            return _bad_request(
                f"incident_not_resolved: incident {incident.id} is not resolved; a post-incident review requires a resolved incident."
            )
        existing = next(
            (p for p in self.config.post_incident_reviews.values() if p.incident_id == incident_id), None
        )
        if existing is not None:
            return _bad_request(
                f"pir_already_exists: post-incident review {existing.id} already exists for incident {incident.id}."
            )
        scheduled_dt, err = self._validate_iso(scheduled_for, "scheduled_for")
        if err is not None:
            return err
        facilitator = self._responder(facilitator_responder_id)
        if facilitator_responder_id is not None and facilitator is None:
            return _not_found(f"Responder {facilitator_responder_id} does not exist.")
        days = self.config.desk_profile.business_day_definitions.post_incident_review
        resolved_dt = _parse_ts(incident.resolved_at)
        resolved_dt = resolved_dt if resolved_dt is not None else self._now_dt()
        review = PostIncidentReview(
            id=self._pir_id(),
            incident_id=incident.id,
            status="draft",
            created_at=self._now(),
            scheduled_for=_fmt_ts(scheduled_dt) if scheduled_dt is not None else None,
            completed_at=None,
            facilitator_responder_id=facilitator.id if facilitator is not None else None,
            due_at=_fmt_ts(_add_business_days(resolved_dt, days, self._holidays())),
            root_cause=None,
            contributing_factors=[],
            lessons_learned=None,
            action_items=[],
        )
        self.config.post_incident_reviews[review.id] = review
        return {"post_incident_review": review.model_dump()}

    @tool
    def complete_post_incident_review(
        self,
        post_incident_review_id: Optional[str] = None,
        root_cause: Optional[str] = None,
        contributing_factors: Optional[List[str]] = None,
        lessons_learned: Optional[str] = None,
        action_items: Optional[List[dict]] = None,
    ) -> dict:
        """Record root cause, lessons learned and dated corrective actions.

        Args:
            post_incident_review_id: Review to complete; required.
            root_cause: Root cause narrative; required.
            contributing_factors: Contributing factors.
            lessons_learned: Lessons learned narrative.
            action_items: Corrective actions of {description, owner_responder_id, due_date}.

        Returns:
            Dictionary with the completed post_incident_review.
        """
        if not post_incident_review_id:
            return _bad_request("post_incident_review_id is required.")
        review = self.config.post_incident_reviews.get(post_incident_review_id)
        if review is None:
            return _not_found(f"No post-incident review with id {post_incident_review_id} exists.")
        if review.status == "completed":
            return _bad_request(f"already_completed: post-incident review {review.id} is already completed.")
        if not root_cause or not root_cause.strip():
            return _bad_request("complete_post_incident_review requires a non-empty root_cause.")
        validated: List[tuple] = []
        for item in action_items or []:
            if not isinstance(item, dict):
                return _bad_request(
                    "Each action_items entry must be an object with description, owner_responder_id and due_date."
                )
            description = item.get("description")
            owner_id = item.get("owner_responder_id")
            due_date = item.get("due_date")
            if not description or not str(description).strip():
                return _bad_request("Each action item requires a non-empty description.")
            if not owner_id or self.config.responders.get(str(owner_id)) is None:
                return _bad_request(
                    f"invalid_owner: action item '{description}' names owner '{owner_id}', which is not a known responder."
                )
            if not due_date or _parse_date(str(due_date)) is None:
                return _bad_request(
                    f"action item '{description}' requires due_date as a valid YYYY-MM-DD date; got '{due_date}'."
                )
            validated.append((str(description).strip(), str(owner_id), str(due_date)))
        planned: List[ActionItem] = []
        for description, owner_id, due_date in validated:
            planned.append(
                ActionItem(
                    id=self._ca_id(),
                    description=description,
                    owner_responder_id=owner_id,
                    due_date=due_date,
                    status="open",
                    closed_at=None,
                )
            )
        now = self._now()
        review.status = "completed"
        review.completed_at = now
        review.root_cause = root_cause.strip()
        review.contributing_factors = [str(f) for f in (contributing_factors or [])]
        review.lessons_learned = lessons_learned
        review.action_items = planned
        return {"post_incident_review": review.model_dump()}

    # ------------------------------------------------------------------ #
    # Derived deadline inventory
    # ------------------------------------------------------------------ #

    def _status_for(self, due_dt: Optional[datetime], now_dt: datetime, met: bool) -> tuple:
        if met:
            return "met", 0
        if due_dt is None:
            return "not_started", 0
        overdue = int((now_dt - due_dt).total_seconds())
        if overdue > 0:
            return "overdue", overdue
        if due_dt.strftime("%Y-%m-%d") == now_dt.strftime("%Y-%m-%d"):
            return "due_today", 0
        return "upcoming", 0

    def _deadline_rows(self) -> List[dict]:
        """Compute every derived dated obligation row against the environment clock."""
        now_dt = self._now_dt()
        rows: List[dict] = []

        for iid in sorted(self.config.incidents):
            incident = self.config.incidents[iid]
            service = self.config.services.get(incident.service_id)
            priority = incident.priority
            title = f"Acknowledge incident #{incident.incident_number} ({incident.title})"
            if incident.status == "triggered":
                due_dt = None
                basis = "service.acknowledgement_timeout unset"
                if service is not None and service.acknowledgement_timeout is not None:
                    due_dt = _timestamp(incident.created_at) + timedelta(seconds=service.acknowledgement_timeout)
                    basis = f"service.acknowledgement_timeout = {service.acknowledgement_timeout}s"
                status_value, overdue = self._status_for(due_dt, now_dt, False)
                rows.append(
                    {
                        "deadline_id": f"DL-INC-{incident.incident_number}-ACK",
                        "kind": "incident_acknowledgement",
                        "related_type": "incident",
                        "related_id": incident.id,
                        "title": title,
                        "due_at": _fmt_ts(due_dt) if due_dt is not None else None,
                        "basis": basis,
                        "status": status_value,
                        "overdue_by_seconds": overdue,
                        "recommended_action": "acknowledge_incident or escalate_incident" if status_value in ("overdue", "due_today") else None,
                    }
                )
                policy = self._policy(incident.escalation_policy.id)
                rules = policy.escalation_rules if policy is not None else []
                if rules:
                    index = min(incident.escalation_level, len(rules)) - 1
                    delay = rules[index].escalation_delay_in_minutes
                    esc_due = _timestamp(incident.last_status_change_at) + timedelta(minutes=delay)
                    status_value, overdue = self._status_for(esc_due, now_dt, False)
                    rows.append(
                        {
                            "deadline_id": f"DL-INC-{incident.incident_number}-ESC",
                            "kind": "incident_escalation",
                            "related_type": "incident",
                            "related_id": incident.id,
                            "title": f"Escalation delay at level {incident.escalation_level} for incident #{incident.incident_number}",
                            "due_at": _fmt_ts(esc_due),
                            "basis": f"escalation_rules[{index}].escalation_delay_in_minutes = {delay}",
                            "status": status_value,
                            "overdue_by_seconds": overdue,
                            "recommended_action": "escalate_incident" if status_value in ("overdue", "due_today") else None,
                        }
                    )
                auto_due = None
                if service is not None and service.auto_resolve_timeout is not None:
                    attached = [a for a in self.config.alerts.values() if a.incident_id == incident.id]
                    if attached:
                        latest = max(attached, key=lambda a: (a.created_at, a.id))
                        auto_due = _timestamp(latest.created_at) + timedelta(seconds=service.auto_resolve_timeout)
                status_value, overdue = self._status_for(auto_due, now_dt, False)
                rows.append(
                    {
                        "deadline_id": f"DL-INC-{incident.incident_number}-AUTO",
                        "kind": "incident_auto_resolve",
                        "related_type": "incident",
                        "related_id": incident.id,
                        "title": f"Auto-resolve review for incident #{incident.incident_number}",
                        "due_at": _fmt_ts(auto_due) if auto_due is not None else None,
                        "basis": (
                            f"service.auto_resolve_timeout = {service.auto_resolve_timeout}s"
                            if service is not None and service.auto_resolve_timeout is not None
                            else "service.auto_resolve_timeout unset"
                        ),
                        "status": status_value,
                        "overdue_by_seconds": overdue,
                        "recommended_action": "resolve_incident or acknowledge_incident" if status_value in ("overdue", "due_today") else None,
                    }
                )
            else:
                met_at = incident.acknowledgements[-1].at if incident.acknowledgements else incident.last_status_change_at
                rows.append(
                    {
                        "deadline_id": f"DL-INC-{incident.incident_number}-ACK",
                        "kind": "incident_acknowledgement",
                        "related_type": "incident",
                        "related_id": incident.id,
                        "title": title,
                        "due_at": None,
                        "basis": "service.acknowledgement_timeout",
                        "status": "met",
                        "met_at": met_at,
                        "overdue_by_seconds": 0,
                        "recommended_action": None,
                    }
                )

            if incident.security_incident and incident.status != "resolved":
                has_assessment = any(
                    b.incident_id == incident.id for b in self.config.breach_assessments.values()
                )
                if not has_assessment:
                    due_dt = _timestamp(incident.created_at) + timedelta(hours=24)
                    status_value, overdue = self._status_for(due_dt, now_dt, False)
                    rows.append(
                        {
                            "deadline_id": f"DL-INC-{incident.incident_number}-BA",
                            "kind": "breach_assessment",
                            "related_type": "incident",
                            "related_id": incident.id,
                            "title": f"Breach assessment for incident #{incident.incident_number}",
                            "due_at": _fmt_ts(due_dt),
                            "basis": "incident.created_at + 24 h (GDPR Art. 33(1) without undue delay)",
                            "status": status_value,
                            "overdue_by_seconds": overdue,
                            "recommended_action": "run_breach_assessment" if status_value in ("overdue", "due_today", "upcoming") else None,
                        }
                    )

            if incident.status == "resolved":
                reviews = [p for p in self.config.post_incident_reviews.values() if p.incident_id == incident.id]
                if not reviews:
                    rows.append(
                        {
                            "deadline_id": f"DL-PIR-{incident.incident_number}",
                            "kind": "post_incident_review",
                            "related_type": "incident",
                            "related_id": incident.id,
                            "title": f"Post-incident review for incident #{incident.incident_number}",
                            "due_at": None,
                            "basis": "incident.resolved_at + 5 business days (computed on resolution)",
                            "status": "not_started",
                            "overdue_by_seconds": 0,
                            "recommended_action": "create_post_incident_review",
                        }
                    )
                else:
                    for review in sorted(reviews, key=lambda p: p.id):
                        due_dt = _parse_ts(review.due_at)
                        met = review.status == "completed"
                        status_value, overdue = self._status_for(due_dt, now_dt, met)
                        rows.append(
                            {
                                "deadline_id": f"DL-PIR-{review.id}",
                                "kind": "post_incident_review",
                                "related_type": "post_incident_review",
                                "related_id": review.id,
                                "title": f"Post-incident review for incident #{incident.incident_number}",
                                "due_at": review.due_at,
                                "basis": "incident.resolved_at + 5 business days (holiday-calendar aware)",
                                "status": status_value,
                                "overdue_by_seconds": overdue,
                                "recommended_action": None if met else "complete_post_incident_review",
                            }
                        )
                        for item in review.action_items:
                            if item.status == "closed":
                                continue
                            item_due = _parse_date(item.due_date)
                            status_value, overdue = self._status_for(item_due, now_dt, False)
                            rows.append(
                                {
                                    "deadline_id": f"DL-{item.id}",
                                    "kind": "corrective_action",
                                    "related_type": "corrective_action",
                                    "related_id": item.id,
                                    "title": f"Corrective action: {item.description}",
                                    "due_at": item.due_date + "T23:59:59Z",
                                    "basis": "post_incident_review.action_items[].due_date",
                                    "status": status_value,
                                    "overdue_by_seconds": overdue,
                                    "recommended_action": "close the corrective action",
                                }
                            )

        for assessment in sorted(self.config.breach_assessments.values(), key=lambda b: b.id):
            for obligation in assessment.obligations:
                if obligation.status == "notified":
                    continue
                due_dt = _parse_ts(obligation.due_at)
                status_value, overdue = self._status_for(due_dt, now_dt, False)
                rows.append(
                    {
                        "deadline_id": f"DL-OB-{assessment.id}-{obligation.obligation_id}",
                        "kind": "regulatory_notification",
                        "related_type": "breach_assessment",
                        "related_id": assessment.id,
                        "title": f"{obligation.legal_basis} notification to {obligation.recipient_name}",
                        "due_at": obligation.due_at,
                        "basis": f"regulatory_clock_catalog[{obligation.code}]: {obligation.clock_description}",
                        "status": status_value,
                        "overdue_by_seconds": overdue,
                        "recommended_action": "submit_privacy_notification",
                    }
                )

        for note in sorted(self.config.privacy_notifications.values(), key=lambda n: (n.due_at, n.id)):
            if note.follow_up_due_at:
                due_dt = _parse_ts(note.follow_up_due_at)
                status_value, overdue = self._status_for(due_dt, now_dt, note.status == "sent")
                rows.append(
                    {
                        "deadline_id": f"DL-{note.id}-FU",
                        "kind": "regulatory_notification",
                        "related_type": "privacy_notification",
                        "related_id": note.id,
                        "title": f"Respond to information request ({note.reference_number or note.recipient_name})",
                        "due_at": note.follow_up_due_at,
                        "basis": "follow_up_due_at set from the regulator acknowledgement",
                        "status": status_value,
                        "overdue_by_seconds": overdue,
                        "recommended_action": "submit_privacy_notification",
                    }
                )
        rows.sort(key=lambda r: (r["due_at"] or "9999", r["deadline_id"]))
        return rows

    @tool
    def list_deadlines(
        self,
        kind: Optional[str] = None,
        status: Optional[str] = None,
        incident_id: Optional[str] = None,
        due_before: Optional[str] = None,
        window_days: Optional[int] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List the derived inventory of every dated obligation.

        Args:
            kind: incident_acknowledgement, incident_auto_resolve, incident_escalation, breach_assessment,
                regulatory_notification, post_incident_review or corrective_action.
            status: upcoming, due_today, overdue, met or not_started.
            incident_id: Only deadlines related to this incident.
            due_before: Only deadlines due at or before this time (RFC 3339).
            window_days: Only deadlines due within this many days of current_time.
            limit: Page size, max 100.
            offset: Paging offset.

        Returns:
            Dictionary with today, current_time, deadlines and the list paging envelope.
        """
        valid_kinds = [
            "incident_acknowledgement",
            "incident_auto_resolve",
            "incident_escalation",
            "breach_assessment",
            "regulatory_notification",
            "post_incident_review",
            "corrective_action",
        ]
        valid_statuses = ["upcoming", "due_today", "overdue", "met", "not_started"]
        if kind is not None and kind not in valid_kinds:
            return _bad_request(f"kind must be one of: {', '.join(valid_kinds)}; got '{kind}'.")
        if status is not None and status not in valid_statuses:
            return _bad_request(f"status must be one of: {', '.join(valid_statuses)}; got '{status}'.")
        if incident_id is not None and incident_id not in self.config.incidents:
            return _not_found(f"No incident with id {incident_id} exists.")
        due_dt, err = self._validate_iso(due_before, "due_before")
        if err is not None:
            return err
        if window_days is not None and (not isinstance(window_days, int) or window_days < 0):
            return _bad_request("window_days must be a non-negative integer.")

        now_dt = self._now_dt()
        window_limit = now_dt + timedelta(days=window_days) if window_days is not None else None
        rows = []
        for row in self._deadline_rows():
            if kind is not None and row["kind"] != kind:
                continue
            if status is not None and row["status"] != status:
                continue
            if incident_id is not None:
                related = row["related_id"]
                if row["related_type"] == "incident":
                    if related != incident_id:
                        continue
                else:
                    owner_incident = self._incident_for_related(row["related_type"], related)
                    if owner_incident != incident_id:
                        continue
            row_due = _parse_ts(row["due_at"]) if row["due_at"] else None
            if due_dt is not None and row_due is not None and row_due > due_dt:
                continue
            if due_dt is not None and row_due is None:
                continue
            if window_limit is not None:
                if row_due is None or row_due > window_limit:
                    continue
            rows.append(row)
        payload = self._envelope("deadlines", rows, limit, offset)
        payload["today"] = self.config.current_time[:10]
        payload["current_time"] = self.config.current_time
        return payload

    def _incident_for_related(self, related_type: str, related_id: str) -> Optional[str]:
        if related_type == "incident":
            return related_id
        if related_type == "breach_assessment":
            assessment = self.config.breach_assessments.get(related_id)
            return assessment.incident_id if assessment is not None else None
        if related_type == "privacy_notification":
            note = self.config.privacy_notifications.get(related_id)
            return note.incident_id if note is not None else None
        if related_type == "post_incident_review":
            review = self.config.post_incident_reviews.get(related_id)
            return review.incident_id if review is not None else None
        if related_type == "corrective_action":
            for review in self.config.post_incident_reviews.values():
                for item in review.action_items:
                    if item.id == related_id:
                        return review.incident_id
        return None

    @tool
    def check_compliance(self, incident_id: Optional[str] = None) -> dict:
        """Audit the desk against its clocks and duties, returning findings and a summary.

        Args:
            incident_id: Restrict the audit to one incident.

        Returns:
            Dictionary with checked_at, findings and a severity summary.
        """
        if incident_id is not None and incident_id not in self.config.incidents:
            return _not_found(f"No incident with id {incident_id} exists.")
        now_dt = self._now_dt()
        findings: List[dict] = []
        counter = {"n": 0}

        def add_finding(
            category: str,
            severity: str,
            related_type: str,
            related_id: str,
            description: str,
            due_at: Optional[str],
            overdue: int,
            incident_number: Optional[int],
            recommended: str,
        ) -> None:
            counter["n"] += 1
            findings.append(
                {
                    "finding_id": f"F-{counter['n']:04d}",
                    "category": category,
                    "severity": severity,
                    "related_type": related_type,
                    "related_id": related_id,
                    "incident_number": incident_number,
                    "due_at": due_at,
                    "overdue_by_seconds": overdue,
                    "description": description,
                    "recommended_action": recommended,
                }
            )

        scoped_incidents = sorted(self.config.incidents)
        if incident_id is not None:
            scoped_incidents = [incident_id]

        for iid in scoped_incidents:
            incident = self.config.incidents[iid]
            service = self.config.services.get(incident.service_id)
            # acknowledgement overdue
            if incident.status == "triggered" and service is not None and service.acknowledgement_timeout is not None:
                due_dt = _timestamp(incident.created_at) + timedelta(seconds=service.acknowledgement_timeout)
                overdue = int((now_dt - due_dt).total_seconds())
                if overdue > 0:
                    add_finding(
                        "acknowledgement_overdue",
                        "critical",
                        "incident",
                        incident.id,
                        f"Incident {incident.id} (priority {incident.priority.summary}, service {incident.service_id}) was "
                        f"triggered at {incident.created_at} and has not been acknowledged within the "
                        f"{service.acknowledgement_timeout}s acknowledgement target; it is now at escalation level "
                        f"{incident.escalation_level}.",
                        _fmt_ts(due_dt),
                        overdue,
                        incident.incident_number,
                        "acknowledge_incident",
                    )
            # escalation due
            if incident.status == "triggered":
                policy = self._policy(incident.escalation_policy.id)
                rules = policy.escalation_rules if policy is not None else []
                if rules:
                    index = min(incident.escalation_level, len(rules)) - 1
                    delay = rules[index].escalation_delay_in_minutes
                    esc_due = _timestamp(incident.last_status_change_at) + timedelta(minutes=delay)
                    overdue = int((now_dt - esc_due).total_seconds())
                    if overdue > 0:
                        total_levels = policy.num_loops * len(rules)
                        if incident.escalation_level < total_levels:
                            add_finding(
                                "escalation_due",
                                "high",
                                "incident",
                                incident.id,
                                f"Incident {incident.id} has been at escalation level {incident.escalation_level} for more "
                                f"than the {delay}-minute escalation delay.",
                                _fmt_ts(esc_due),
                                overdue,
                                incident.incident_number,
                                "escalate_incident",
                            )
            # auto resolve breached
            if incident.status != "resolved" and service is not None and service.auto_resolve_timeout is not None:
                attached = [a for a in self.config.alerts.values() if a.incident_id == incident.id]
                triggered = [a for a in attached if a.status == "triggered"]
                if triggered:
                    latest = max(triggered, key=lambda a: (a.created_at, a.id))
                    auto_due = _timestamp(latest.created_at) + timedelta(seconds=service.auto_resolve_timeout)
                    overdue = int((now_dt - auto_due).total_seconds())
                    if overdue > 0:
                        add_finding(
                            "auto_resolve_breached",
                            "high",
                            "incident",
                            incident.id,
                            f"Incident {incident.id} still has {len(triggered)} triggered alert(s) past the "
                            f"{service.auto_resolve_timeout}s auto-resolve timeout.",
                            _fmt_ts(auto_due),
                            overdue,
                            incident.incident_number,
                            "resolve_incident",
                        )
            # assessment not run
            if incident.security_incident:
                has_assessment = any(b.incident_id == incident.id for b in self.config.breach_assessments.values())
                if not has_assessment:
                    due_dt = _timestamp(incident.created_at) + timedelta(hours=24)
                    overdue = int((now_dt - due_dt).total_seconds())
                    if incident.status == "resolved" or overdue > 0:
                        add_finding(
                            "assessment_not_run",
                            "high",
                            "incident",
                            incident.id,
                            f"Security incident {incident.id} ({incident.incident_category}) has no breach assessment. "
                            "The desk's internal target is 24 hours from declaration (GDPR Art. 33(1) 'without undue delay').",
                            _fmt_ts(due_dt),
                            max(overdue, 0),
                            incident.incident_number,
                            "run_breach_assessment",
                        )
            # pir missing / overdue
            if incident.status == "resolved":
                reviews = [p for p in self.config.post_incident_reviews.values() if p.incident_id == incident.id]
                if not reviews:
                    priority_order = incident.priority.id
                    if priority_order in ("P1T1", "P2H2") or incident.escalation_level >= 2:
                        add_finding(
                            "pir_missing",
                            "high",
                            "incident",
                            incident.id,
                            f"Resolved incident {incident.id} ({incident.priority.summary}) has no post-incident review.",
                            incident.resolved_at,
                            0,
                            incident.incident_number,
                            "create_post_incident_review",
                        )
                for review in reviews:
                    if review.status != "completed":
                        due_dt = _parse_ts(review.due_at)
                        overdue = int((now_dt - due_dt).total_seconds()) if due_dt is not None else 0
                        if overdue > 0:
                            add_finding(
                                "pir_overdue",
                                "medium",
                                "post_incident_review",
                                review.id,
                                f"Post-incident review {review.id} for incident {incident.id} is past its due time and "
                                f"still '{review.status}'.",
                                review.due_at,
                                overdue,
                                incident.incident_number,
                                "complete_post_incident_review",
                            )
                    for item in review.action_items:
                        if item.status == "closed":
                            continue
                        due_dt = _parse_date(item.due_date)
                        overdue = int((now_dt - due_dt).total_seconds()) if due_dt is not None else 0
                        if overdue > 0:
                            add_finding(
                                "corrective_action_overdue",
                                "medium",
                                "corrective_action",
                                item.id,
                                f"Corrective action {item.id} ('{item.description}') is past its {item.due_date} due date.",
                                item.due_date + "T23:59:59Z",
                                overdue,
                                incident.incident_number,
                                "close the corrective action",
                            )

        # response actions planned but not executed
        for action in sorted(self.config.response_actions.values(), key=lambda a: a.id):
            if action.status != "planned":
                continue
            if incident_id is not None and action.incident_id != incident_id:
                continue
            incident = self.config.incidents.get(action.incident_id)
            if incident is None:
                continue
            reference = None
            for entry in sorted(self.config.incident_log_entries.values(), key=lambda e: e.id):
                if entry.incident_id == incident.id and entry.type in ("trigger_log_entry", "escalate_log_entry"):
                    reference = _timestamp(entry.created_at)
            grace = timedelta(minutes=15)
            due_dt = (reference or now_dt) + grace
            if (now_dt - (reference or now_dt)) > grace:
                overdue = int((now_dt - due_dt).total_seconds())
                add_finding(
                    "action_planned_not_executed",
                    "high",
                    "response_action",
                    action.id,
                    f"Response action {action.id} ({action.action_type} on {action.target}) has been in status 'planned' "
                    f"for more than 15 minutes on incident {incident.id}.",
                    _fmt_ts(due_dt),
                    max(overdue, 0),
                    incident.incident_number,
                    "record_response_action",
                )

        # regulatory notifications overdue and follow-ups
        for note in sorted(self.config.privacy_notifications.values(), key=lambda n: (n.due_at, n.id)):
            if incident_id is not None and note.incident_id != incident_id:
                continue
            if note.status in ("pending", "sent"):
                due_dt = _parse_ts(note.due_at)
                overdue = int((now_dt - due_dt).total_seconds()) if due_dt is not None else 0
                if overdue > 0 and note.status == "pending":
                    add_finding(
                        "regulatory_notification_overdue",
                        "critical",
                        "privacy_notification",
                        note.id,
                        f"Obligation {note.obligation_id} ({note.legal_basis}) to {note.recipient_name} is overdue: due "
                        f"{note.due_at}, still '{note.status}'.",
                        note.due_at,
                        overdue,
                        None,
                        "submit_privacy_notification",
                    )
            if note.follow_up_due_at and note.status == "information_requested":
                due_dt = _parse_ts(note.follow_up_due_at)
                overdue = int((now_dt - due_dt).total_seconds()) if due_dt is not None else 0
                if overdue > 0:
                    add_finding(
                        "information_request_overdue",
                        "high",
                        "privacy_notification",
                        note.id,
                        f"Information request {note.reference_number or note.recipient_name} on notification {note.id} "
                        f"is past its {note.follow_up_due_at} follow-up due time.",
                        note.follow_up_due_at,
                        overdue,
                        None,
                        "submit_privacy_notification",
                    )

        # obligations that are due but unrealised
        for assessment in sorted(self.config.breach_assessments.values(), key=lambda b: b.id):
            if incident_id is not None and assessment.incident_id != incident_id:
                continue
            for obligation in assessment.obligations:
                if obligation.status != "pending":
                    continue
                due_dt = _parse_ts(obligation.due_at)
                overdue = int((now_dt - due_dt).total_seconds()) if due_dt is not None else 0
                if overdue > 0:
                    add_finding(
                        "regulatory_notification_overdue",
                        "critical",
                        "breach_assessment",
                        assessment.id,
                        f"Obligation {obligation.obligation_id} ({obligation.legal_basis}) to {obligation.recipient_name} "
                        f"on assessment {assessment.id} is overdue and has no notification.",
                        obligation.due_at,
                        overdue,
                        None,
                        "submit_privacy_notification",
                    )

        # component status stale
        open_incident_ids = [
            i.id for i in self.config.incidents.values() if i.status != "resolved"
        ]
        if incident_id is not None:
            open_incident_ids = [incident_id] if incident_id in open_incident_ids else []
        for bid in sorted(self.config.business_services):
            bs = self.config.business_services[bid]
            if bs.status == "operational":
                continue
            if bs.status_updated_by_incident_id is None:
                continue
            if bs.status_updated_by_incident_id not in open_incident_ids:
                continue
            base = _parse_ts(bs.status_updated_at or self.config.current_time)
            if base is None:
                continue
            due_dt = base + timedelta(minutes=60)
            if now_dt > due_dt:
                update_times = [
                    _timestamp(u.created_at)
                    for u in self.config.incident_updates.values()
                    if u.incident_id == bs.status_updated_by_incident_id
                ]
                latest_update = max(update_times) if update_times else None
                if latest_update is not None and latest_update >= due_dt:
                    continue
                overdue = int((now_dt - due_dt).total_seconds())
                add_finding(
                    "component_status_stale",
                    "medium",
                    "business_service",
                    bs.id,
                    f"Business service {bs.id} is '{bs.status}' because of open incident "
                    f"{bs.status_updated_by_incident_id} but has had no customer-facing update in the last 60 minutes.",
                    _fmt_ts(due_dt),
                    max(overdue, 0),
                    None,
                    "create_incident_update",
                )

        findings.sort(key=lambda f: (f["finding_id"],))
        critical = sum(1 for f in findings if f["severity"] == "critical")
        high = sum(1 for f in findings if f["severity"] == "high")
        medium = sum(1 for f in findings if f["severity"] == "medium")
        return {
            "checked_at": self.config.current_time,
            "findings": findings,
            "summary": {
                "total": len(findings),
                "critical": critical,
                "high": high,
                "medium": medium,
                "compliant": critical == 0,
            },
        }


# --------------------------------------------------------------------------- #
# Authoring validation hook
# --------------------------------------------------------------------------- #


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a Seed/Advance edit against the desk's domain invariants.

    Args:
        before: State dump before the edit.
        after: State dump after the edit.
        mode: Either "seed" or "advance".

    Raises:
        ValueError: When the edit breaks a domain invariant.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance'; got '{mode}'.")

    incidents = after.get("incidents", {}) or {}
    services = after.get("services", {}) or {}
    responders = after.get("responders", {}) or {}
    policies = after.get("escalation_policies", {}) or {}
    alerts = after.get("alerts", {}) or {}
    assets = after.get("information_assets", {}) or {}
    business_services = after.get("business_services", {}) or {}
    assessments = after.get("breach_assessments", {}) or {}
    notifications = after.get("privacy_notifications", {}) or {}
    reviews = after.get("post_incident_reviews", {}) or {}

    # Referential integrity.
    for iid, incident in incidents.items():
        if incident.get("service_id") not in services:
            raise ValueError(
                f"incident {iid} references service '{incident.get('service_id')}', which does not exist; "
                "supply a service id present in /services."
            )
        bs_id = incident.get("business_service_id")
        if bs_id and bs_id not in business_services:
            raise ValueError(
                f"incident {iid} references business service '{bs_id}', which does not exist."
            )
        policy_ref = incident.get("escalation_policy") or {}
        if policy_ref.get("id") and policy_ref.get("id") not in policies:
            raise ValueError(
                f"incident {iid} references escalation policy '{policy_ref.get('id')}', which does not exist."
            )
        status = incident.get("status")
        if status not in INCIDENT_STATUSES:
            raise ValueError(
                f"incident {iid} has status '{status}'; accepted values are {', '.join(INCIDENT_STATUSES)}."
            )
        if status == "resolved":
            if not incident.get("resolved_at"):
                raise ValueError(f"incident {iid} is resolved but has no resolved_at timestamp.")
            if not incident.get("resolution_code"):
                raise ValueError(
                    f"incident {iid} is resolved but has no resolution_code; accepted values are "
                    + ", ".join(RESOLUTION_CODES)
                    + "."
                )
            if incident.get("resolution_code") not in RESOLUTION_CODES:
                raise ValueError(
                    f"incident {iid} has resolution_code '{incident.get('resolution_code')}'; accepted values are "
                    + ", ".join(RESOLUTION_CODES)
                    + "."
                )
        if incident.get("incident_category") and incident.get("incident_category") not in INCIDENT_CATEGORIES:
            raise ValueError(
                f"incident {iid} has incident_category '{incident.get('incident_category')}'; accepted values are "
                + ", ".join(INCIDENT_CATEGORIES)
                + "."
            )
        assignments = incident.get("assignments") or []
        for assignment in assignments:
            assignee = assignment.get("assignee") or {}
            if assignee.get("id") and assignee.get("id") not in responders:
                raise ValueError(
                    f"incident {iid} has assignment to responder '{assignee.get('id')}', which does not exist."
                )
        for ack in incident.get("acknowledgements") or []:
            acknowledger = ack.get("acknowledger") or {}
            if acknowledger.get("id") and acknowledger.get("id") not in responders:
                raise ValueError(
                    f"incident {iid} has acknowledgement by responder '{acknowledger.get('id')}', which does not exist."
                )

    for aid, alert in alerts.items():
        if alert.get("service_id") not in services:
            raise ValueError(
                f"alert {aid} references service '{alert.get('service_id')}', which does not exist."
            )
        incident_id = alert.get("incident_id")
        if incident_id and incident_id not in incidents:
            raise ValueError(
                f"alert {aid} is attached to incident '{incident_id}', which does not exist."
            )
        if alert.get("status") not in ALERT_STATUSES:
            raise ValueError(
                f"alert {aid} has status '{alert.get('status')}'; accepted values are {', '.join(ALERT_STATUSES)}."
            )

    for bid, bs in business_services.items():
        for sid in bs.get("service_ids") or []:
            if sid not in services:
                raise ValueError(f"business service {bid} references service '{sid}', which does not exist.")
        for asset_id in bs.get("asset_ids") or []:
            if asset_id not in assets:
                raise ValueError(f"business service {bid} references asset '{asset_id}', which does not exist.")
        if bs.get("status") not in COMPONENT_STATUSES:
            raise ValueError(
                f"business service {bid} has status '{bs.get('status')}'; accepted values are "
                + ", ".join(COMPONENT_STATUSES)
                + "."
            )

    for aid, asset in assets.items():
        if asset.get("business_service_id") and asset.get("business_service_id") not in business_services:
            raise ValueError(
                f"information asset {aid} references business service '{asset.get('business_service_id')}', "
                "which does not exist."
            )
        for cat in asset.get("data_classifications") or []:
            if cat not in DATA_CLASSIFICATIONS:
                raise ValueError(
                    f"information asset {aid} has data classification '{cat}'; accepted values are "
                    + ", ".join(DATA_CLASSIFICATIONS)
                    + "."
                )

    for assessment_id, assessment in assessments.items():
        incident_id = assessment.get("incident_id")
        if incident_id not in incidents:
            raise ValueError(
                f"breach assessment {assessment_id} references incident '{incident_id}', which does not exist."
            )
        for asset_id in assessment.get("asset_ids") or []:
            if asset_id not in assets:
                raise ValueError(
                    f"breach assessment {assessment_id} references asset '{asset_id}', which does not exist."
                )
        for cat in assessment.get("data_categories") or []:
            if cat not in DATA_CLASSIFICATIONS:
                raise ValueError(
                    f"breach assessment {assessment_id} has data category '{cat}'; accepted values are "
                    + ", ".join(DATA_CLASSIFICATIONS)
                    + "."
                )
        if assessment.get("risk_of_harm") not in RISK_OF_HARM_LEVELS:
            raise ValueError(
                f"breach assessment {assessment_id} has risk_of_harm '{assessment.get('risk_of_harm')}'; "
                "accepted values are " + ", ".join(RISK_OF_HARM_LEVELS) + "."
            )
        if assessment.get("status") not in ASSESSMENT_STATUSES:
            raise ValueError(
                f"breach assessment {assessment_id} has status '{assessment.get('status')}'; accepted values are "
                + ", ".join(ASSESSMENT_STATUSES)
                + "."
            )
        if assessment.get("determination") not in DETERMINATIONS:
            raise ValueError(
                f"breach assessment {assessment_id} has determination '{assessment.get('determination')}'; "
                "accepted values are " + ", ".join(DETERMINATIONS) + "."
            )
        obligations = assessment.get("obligations") or []
        codes = [o.get("obligation_id") for o in obligations]
        if len(codes) != len(set(codes)):
            raise ValueError(f"breach assessment {assessment_id} has duplicate obligation ids.")
        for obligation in obligations:
            if obligation.get("status") not in OBLIGATION_STATUSES:
                raise ValueError(
                    f"breach assessment {assessment_id} obligation {obligation.get('obligation_id')} has status "
                    f"'{obligation.get('status')}'; accepted values are {', '.join(OBLIGATION_STATUSES)}."
                )
            if obligation.get("status") == "notified" and not obligation.get("notification_id"):
                raise ValueError(
                    f"breach assessment {assessment_id} obligation {obligation.get('obligation_id')} is notified "
                    "but has no notification_id; link the privacy notification that realised it."
                )
            notification_id = obligation.get("notification_id")
            if notification_id and notification_id not in notifications:
                raise ValueError(
                    f"breach assessment {assessment_id} obligation {obligation.get('obligation_id')} links "
                    f"notification '{notification_id}', which does not exist."
                )

    for note_id, note in notifications.items():
        assessment_id = note.get("breach_assessment_id")
        assessment = assessments.get(assessment_id)
        if assessment is None:
            raise ValueError(
                f"privacy notification {note_id} references breach assessment '{assessment_id}', which does not exist."
            )
        assessment_obligations = {o.get("obligation_id") for o in assessment.get("obligations") or []}
        if note.get("obligation_id") not in assessment_obligations:
            raise ValueError(
                f"privacy notification {note_id} references obligation '{note.get('obligation_id')}', which does not "
                f"exist on assessment {assessment_id}; accepted obligation ids are "
                + ", ".join(sorted(str(o) for o in assessment_obligations))
                + "."
            )
        if note.get("recipient_type") not in NOTIFICATION_RECIPIENT_TYPES:
            raise ValueError(
                f"privacy notification {note_id} has recipient_type '{note.get('recipient_type')}'; accepted values "
                "are " + ", ".join(NOTIFICATION_RECIPIENT_TYPES) + "."
            )
        if note.get("status") not in NOTIFICATION_STATUSES:
            raise ValueError(
                f"privacy notification {note_id} has status '{note.get('status')}'; accepted values are "
                + ", ".join(NOTIFICATION_STATUSES)
                + "."
            )
        if note.get("status") != "pending" and not note.get("sent_at"):
            raise ValueError(
                f"privacy notification {note_id} has status '{note.get('status')}' but no sent_at timestamp."
            )

    for review_id, review in reviews.items():
        incident_id = review.get("incident_id")
        incident = incidents.get(incident_id)
        if incident is None:
            raise ValueError(
                f"post-incident review {review_id} references incident '{incident_id}', which does not exist."
            )
        if incident.get("status") != "resolved":
            raise ValueError(
                f"post-incident review {review_id} is attached to incident {incident_id} with status "
                f"'{incident.get('status')}'; a review requires a resolved incident."
            )
        if review.get("status") not in PIR_STATUSES:
            raise ValueError(
                f"post-incident review {review_id} has status '{review.get('status')}'; accepted values are "
                + ", ".join(PIR_STATUSES)
                + "."
            )
        for item in review.get("action_items") or []:
            if item.get("status") not in ACTION_ITEM_STATUSES:
                raise ValueError(
                    f"post-incident review {review_id} action item {item.get('id')} has status "
                    f"'{item.get('status')}'; accepted values are {', '.join(ACTION_ITEM_STATUSES)}."
                )
            if item.get("owner_responder_id") not in responders:
                raise ValueError(
                    f"post-incident review {review_id} action item {item.get('id')} names owner "
                    f"'{item.get('owner_responder_id')}', which is not a known responder."
                )
            if _parse_date(str(item.get("due_date", ""))) is None:
                raise ValueError(
                    f"post-incident review {review_id} action item {item.get('id')} has due_date "
                    f"'{item.get('due_date')}'; supply a valid YYYY-MM-DD date."
                )

    for action_id, action in (after.get("response_actions", {}) or {}).items():
        if action.get("incident_id") not in incidents:
            raise ValueError(
                f"response action {action_id} references incident '{action.get('incident_id')}', which does not exist."
            )
        if action.get("action_type") not in ACTION_PHASE_BY_TYPE:
            raise ValueError(
                f"response action {action_id} has action_type '{action.get('action_type')}'; accepted values are "
                + ", ".join(RESPONSE_ACTION_TYPES)
                + "."
            )
        expected_phase = ACTION_PHASE_BY_TYPE[action.get("action_type")]
        if action.get("phase") != expected_phase:
            raise ValueError(
                f"response action {action_id} has phase '{action.get('phase')}' but action_type "
                f"'{action.get('action_type')}' requires phase '{expected_phase}'."
            )
        if action.get("status") not in ACTION_STATUSES:
            raise ValueError(
                f"response action {action_id} has status '{action.get('status')}'; accepted values are "
                + ", ".join(ACTION_STATUSES)
                + "."
            )
        asset_id = action.get("asset_id")
        if asset_id and asset_id not in assets:
            raise ValueError(f"response action {action_id} references asset '{asset_id}', which does not exist.")

    if mode == "seed":
        # Fixture identity and committed history may be authored, but the desk configuration
        # must stay internally consistent and the incident numbering floor must be respected.
        profile = after.get("desk_profile", {}) or {}
        if not profile.get("desk_id"):
            raise ValueError("desk_profile.desk_id must be a non-empty string.")
        if not profile.get("holiday_calendar"):
            raise ValueError("desk_profile.holiday_calendar must be a non-empty string.")
        return

    # Advance may move operational effects only; never rewrite committed history.
    for iid, incident in incidents.items():
        previous = (before.get("incidents", {}) or {}).get(iid)
        if previous is None:
            continue
        for immutable in ("incident_number", "created_at", "service_id"):
            if incident.get(immutable) != previous.get(immutable):
                raise ValueError(
                    f"incident {iid} field '{immutable}' is committed history and cannot change "
                    f"(was '{previous.get(immutable)}', now '{incident.get(immutable)}')."
                )
    for aid, alert in alerts.items():
        previous = (before.get("alerts", {}) or {}).get(aid)
        if previous is None:
            continue
        if alert.get("alert_key") != previous.get("alert_key"):
            raise ValueError(
                f"alert {aid} field 'alert_key' is committed history and cannot change."
            )
    for note_id, note in notifications.items():
        previous = (before.get("privacy_notifications", {}) or {}).get(note_id)
        if previous is None:
            continue
        for immutable in ("obligation_id", "due_at", "breach_assessment_id"):
            if note.get(immutable) != previous.get(immutable):
                raise ValueError(
                    f"privacy notification {note_id} field '{immutable}' is committed history and cannot change."
                )
    for assessment_id, assessment in assessments.items():
        previous = (before.get("breach_assessments", {}) or {}).get(assessment_id)
        if previous is None:
            continue
        for immutable in ("incident_id", "version", "created_at"):
            if assessment.get(immutable) != previous.get(immutable):
                raise ValueError(
                    f"breach assessment {assessment_id} field '{immutable}' is committed history and cannot change."
                )


def advance(state: dict, new_time: str) -> dict:
    """Advance the environment clock.

    Args:
        state: The complete state dump.
        new_time: The new RFC 3339 timestamp.

    Returns:
        The updated state dump.
    """
    updated = dict(state)
    updated["current_time"] = new_time
    profile = dict(updated.get("desk_profile") or {})
    profile["current_time"] = new_time
    profile["today"] = new_time[:10]
    updated["desk_profile"] = profile
    return updated


TOOL_CLASS = SecurityIncidentResponseDesk
