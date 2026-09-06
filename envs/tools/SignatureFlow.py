"""SignatureFlow — DocuSign eSignature REST API v2.1 + Agreement Manager reproduction.

State schema (Pydantic v2) plus the environment/tool class. The environment is
loadable with an empty dict and every state change is captured in self.config so
model_dump() round-trips deterministically.
"""

from datetime import datetime, timedelta, timezone
import hashlib
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Module constants
# ---------------------------------------------------------------------------
HORIZON = "2025-07-31T00:00:00Z"  # 60 sim days after the episode start

TAB_COLLECTION_KEYS = {
    "sign_here_tabs", "initial_here_tabs", "date_signed_tabs", "text_tabs", "full_name_tabs",
    "email_tabs", "email_address_tabs", "checkbox_tabs", "radio_group_tabs", "list_tabs",
    "number_tabs", "date_tabs", "formula_tabs", "note_tabs", "approve_tabs", "decline_tabs",
    "company_tabs", "envelope_id_tabs", "first_name_tabs", "last_name_tabs", "notarize_tabs",
    "signer_attachment_tabs", "smart_section_tabs", "ssn_tabs", "title_tabs", "view_tabs",
    "zip_tabs",
}

RECIPIENT_COLLECTION_MAP = {
    "signers": "signers",
    "carbon_copies": "carbon_copies",
    "certified_deliveries": "certified_deliveries",
    "in_person_signers": "in_person_signers",
    "agents": "agents",
    "editors": "editors",
    "intermediaries": "intermediaries",
    "witnesses": "witnesses",
    "seals": "seals",
}

TYPE_BY_COLLECTION = {
    "signers": "signer",
    "carbon_copies": "carbonCopy",
    "certified_deliveries": "certifiedDelivery",
    "in_person_signers": "inPersonSigner",
    "agents": "agent",
    "editors": "editor",
    "intermediaries": "intermediary",
    "witnesses": "witness",
    "seals": "seal",
}

COLLECTION_BY_TYPE = {v: k for k, v in TYPE_BY_COLLECTION.items()}


def _snake(name):
    out = []
    for ch in name:
        if ch.isupper():
            out.append("_")
            out.append(ch.lower())
        else:
            out.append(ch)
    return "".join(out)


def _camel(name):
    parts = name.split("_")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


def _snake_dict_keys(d):
    if not d:
        return {}
    return {_snake(k): v for k, v in d.items()}


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class ErrorDetails(BaseModel):
    """Error body returned for all refused requests."""
    error_code: str = Field(default="", description="Machine-readable error code, e.g. ANCHOR_TAB_NOT_FOUND.")
    message: str = Field(default="", description="Human-readable error message.")


class IdLookupResult(BaseModel):
    """Result of an ID Check authentication attempt."""
    status: str = Field(default="", description="passed, failed, or not_set.")
    failure_description: str = Field(default="", description="Details when the ID check fails.")


class RecipientAuthenticationStatus(BaseModel):
    """Read-only authentication results for a recipient."""
    id_lookup_result: Optional[IdLookupResult] = Field(default=None, description="ID Check result.")


class Tab(BaseModel):
    """A signing field attached to a recipient (any tab type)."""
    tab_id: str = Field(default="", description="Unique tab identifier, read-only after placement; empty when placement fails.")
    tab_label: str = Field(default="", description="Label used to reference the tab and to pre-fill senderRequired values.")
    document_id: str = Field(default="", description="Document the tab is on.")
    page_number: str = Field(default="1", description="Page where the tab is placed; required for coordinate placement.")
    recipient_id: str = Field(default="", description="Owning recipient id.")
    x_position: str = Field(default="", description="X coordinate at 72 DPI document resolution.")
    y_position: str = Field(default="", description="Y coordinate at 72 DPI document resolution.")
    anchor_string: str = Field(default="", description="Text in the document to anchor the tab to.")
    anchor_x_offset: str = Field(default="", description="Horizontal offset from the anchor.")
    anchor_y_offset: str = Field(default="", description="Vertical offset from the anchor.")
    anchor_units: str = Field(default="pixels", description="pixels, inches, mms, or cms.")
    anchor_ignore_if_not_present: str = Field(default="false", description="true/false; silently ignore missing anchors.")
    required: str = Field(default="false", description="true/false; signer must complete the tab.")
    locked: str = Field(default="false", description="true/false; signer cannot change the value.")
    value: str = Field(default="", description="Pre-filled or captured value.")
    optional: str = Field(default="false", description="true/false for signHere/initialHere.")
    scale_value: str = Field(default="1", description="Signature size.")
    tab_order: str = Field(default="", description="Positive integer navigation order.")
    conditional_parent_label: str = Field(default="", description="Parent tab label controlling visibility.")
    conditional_parent_value: str = Field(default="", description="Parent value that reveals the tab; checkbox/radio use 'on'.")
    font: str = Field(default="", description="Font name per API enum.")
    font_size: str = Field(default="", description="Font size per API enum, e.g. Size12.")
    font_color: str = Field(default="", description="Font color per API enum.")
    bold: str = Field(default="false", description="true/false typography flag.")
    italic: str = Field(default="false", description="true/false typography flag.")
    underline: str = Field(default="false", description="true/false typography flag.")
    template_locked: str = Field(default="false", description="true/false template governance.")
    template_required: str = Field(default="false", description="true/false template governance.")
    sender_required: str = Field(default="false", description="true/false; the sender must provide the value before signing.")
    error_details: Optional[ErrorDetails] = Field(default=None, description="Present when the tab was not placed, e.g. ANCHOR_TAB_NOT_FOUND.")


class Recipient(BaseModel):
    """One recipient of an envelope."""
    recipient_id: str = Field(default="", description="Local reference for tabs, unique within the envelope.")
    recipient_id_guid: str = Field(default="", description="Globally unique GUID per envelope, read-only.")
    name: str = Field(default="", description="Full legal name.")
    email: str = Field(default="", description="Notification email.")
    routing_order: str = Field(default="1", description="Signing order; same value means parallel.")
    role_name: str = Field(default="", description="Template role this recipient fills.")
    client_user_id: str = Field(default="", description="Non-null makes the recipient an embedded/captive signer.")
    recipient_type: str = Field(default="signer", description="signer, carbonCopy, certifiedDelivery, etc.")
    status: str = Field(default="created", description="created, sent, delivered, signed, completed, declined, autoresponded, authenticationFailed, or faxpending.")
    signed_datetime: str = Field(default="", description="ISO 8601 timestamp when the recipient signed.")
    delivered_datetime: str = Field(default="", description="ISO 8601 timestamp when the recipient viewed the documents.")
    declined_datetime: str = Field(default="", description="ISO 8601 timestamp when the recipient declined.")
    declined_reason: str = Field(default="", description="Why the recipient declined.")
    access_code: str = Field(default="", description="Code required to open the envelope.")
    require_id_lookup: str = Field(default="false", description="true/false; whether ID check is required.")
    id_check_configuration_name: str = Field(default="", description="Phone Auth $, SMS Auth $, or ID Check $.")
    phone_authentication: Dict[str, List[str]] = Field(default_factory=dict, description="Phone auth numbers.")
    sms_authentication: Dict[str, List[str]] = Field(default_factory=dict, description="SMS auth numbers.")
    id_check_information_input: Dict[str, List[Dict[str, str]]] = Field(default_factory=dict, description="Pre-populated ID-check answers.")
    recipient_authentication_status: Optional[RecipientAuthenticationStatus] = Field(default=None, description="Read-only auth results.")
    note: str = Field(default="", description="Per-recipient note shown in the signing email.")
    email_notification: Dict[str, str] = Field(default_factory=dict, description="Per-recipient email overrides.")
    tabs: Dict[str, List[Tab]] = Field(default_factory=dict, description="Tabs grouped by tab type.")
    template_locked: str = Field(default="false", description="true/false template governance flag.")
    template_required: str = Field(default="false", description="true/false template governance flag.")
    total_tab_count: str = Field(default="0", description="Number of placed tabs assigned, read-only.")
    last_sent_datetime: str = Field(default="", description="Internal simulation field: when the recipient was last sent/re-sent.")
    reminders_sent: int = Field(default=0, ge=0, description="Internal simulation field: number of reminders sent to this recipient.")


class EnvelopeRecipients(BaseModel):
    """Recipient collections grouped by recipient type."""
    signers: List[Recipient] = Field(default_factory=list, description="Signer recipients.")
    carbon_copies: List[Recipient] = Field(default_factory=list, description="Carbon copy recipients.")
    certified_deliveries: List[Recipient] = Field(default_factory=list, description="Certified delivery recipients.")
    in_person_signers: List[Recipient] = Field(default_factory=list, description="In-person signers.")
    agents: List[Recipient] = Field(default_factory=list, description="Agent recipients.")
    editors: List[Recipient] = Field(default_factory=list, description="Editor recipients.")
    intermediaries: List[Recipient] = Field(default_factory=list, description="Intermediary recipients.")
    witnesses: List[Recipient] = Field(default_factory=list, description="Witness recipients.")
    seals: List[Recipient] = Field(default_factory=list, description="Seal recipients.")
    current_routing_order: str = Field(default="", description="Active routing step.")
    recipient_count: str = Field(default="0", description="Total number of recipients.")


class Document(BaseModel):
    """A document attached to an envelope or template."""
    document_id: str = Field(default="", description="Unique within the envelope; referenced by tabs.")
    name: str = Field(default="", description="Document name.")
    file_extension: str = Field(default="pdf", description="pdf, docx, html, etc.; non-PDF files are converted to PDF.")
    document_base64: str = Field(default="", description="Base64 document bytes for inline content.")
    remote_url: str = Field(default="", description="Alternative content source.")
    order: str = Field(default="1", description="Display order.")
    pages: str = Field(default="", description="Page count, read-only.")
    display: str = Field(default="inline", description="inline, modal, or download.")
    include_in_download: str = Field(default="true", description="true/false; whether included in the combined download.")
    transform_pdf_fields: str = Field(default="false", description="true/false; convert PDF form fields into tabs.")
    document_fields: List[Dict[str, str]] = Field(default_factory=list, description="Custom document metadata name/value pairs.")
    signer_must_acknowledge: str = Field(default="", description="no_interaction, view, accept, or view_accept.")
    authoritative_copy: bool = Field(default=False, description="Authoritative-copy flag; such documents cannot be purged.")
    anchors: List[str] = Field(default_factory=list, description="Internal simulation field: anchor strings present in the document text; empty means all anchors are present.")


class EnvelopeCustomField(BaseModel):
    """An envelope-level custom field."""
    field_id: str = Field(default="", description="Unique field identifier.")
    name: str = Field(default="", description="Custom field name.")
    value: str = Field(default="", description="Field value, up to 100 characters.")
    required: str = Field(default="false", description="true/false; whether the field is required.")
    show: str = Field(default="false", description="true/false; displays the value on the certificate of completion.")
    list_items: List[str] = Field(default_factory=list, description="Allowed values for list custom fields.")


class CustomFields(BaseModel):
    """Envelope-level text and list custom fields."""
    text_custom_fields: List[EnvelopeCustomField] = Field(default_factory=list, description="Text custom fields.")
    list_custom_fields: List[EnvelopeCustomField] = Field(default_factory=list, description="List custom fields.")


class Reminders(BaseModel):
    """Reminder settings for an envelope."""
    reminder_enabled: str = Field(default="false", description="true/false; whether reminders are sent.")
    reminder_delay: int = Field(default=0, ge=0, description="Days after receipt before the first reminder.")
    reminder_frequency: int = Field(default=0, ge=0, description="Days between reminders.")


class Expirations(BaseModel):
    """Expiration settings for an envelope."""
    expire_enabled: str = Field(default="false", description="true/false; whether the envelope expires.")
    expire_after: int = Field(default=0, ge=0, description="Days the envelope is active before expiry.")
    expire_warn: int = Field(default=0, ge=0, description="Days before expiry to send a warning; 0 means no warning.")


class Notification(BaseModel):
    """Effective reminder and expiration settings for an envelope."""
    use_account_defaults: str = Field(default="true", description="true/false; whether account defaults are used.")
    reminders: Reminders = Field(default_factory=Reminders, description="Reminder settings.")
    expirations: Expirations = Field(default_factory=Expirations, description="Expiration settings.")


class NotificationDefaults(BaseModel):
    """The hidden account-level notification defaults (flat shape)."""
    expire_enabled: str = Field(default="true", description="true/false; whether expiration is enabled by default.")
    expire_after: int = Field(default=30, ge=0, description="Default days active before expiry.")
    expire_warn: int = Field(default=5, ge=0, description="Default days before expiry to warn.")
    reminder_enabled: str = Field(default="true", description="true/false; whether reminders are enabled by default.")
    reminder_delay: int = Field(default=3, ge=0, description="Default reminder delay in days.")
    reminder_frequency: int = Field(default=7, ge=0, description="Default reminder frequency in days.")


class AuditEventField(BaseModel):
    """A name/value pair inside an audit event."""
    name: str = Field(default="", description="Field name, e.g. Sent, Viewed, Signed, Declined, Voided, Corrected.")
    value: str = Field(default="", description="Field value.")
    original_value: str = Field(default="", description="Original value before change.")


class EnvelopeAuditEvent(BaseModel):
    """One chronological audit event for an envelope."""
    event_fields: List[AuditEventField] = Field(default_factory=list, description="Name/value pairs for this event.")


class TemplateRole(BaseModel):
    """A role filled when creating an envelope from a template."""
    name: str = Field(default="", description="Recipient name filling the role.")
    email: str = Field(default="", description="Recipient email filling the role.")
    role_name: str = Field(default="", description="Template role being filled; must match exactly.")
    client_user_id: str = Field(default="", description="Non-null makes the role an embedded signer.")
    default_recipient: str = Field(default="false", description="true/false default recipient for the role.")
    routing_order: str = Field(default="", description="Overrides the role routing order.")
    access_code: str = Field(default="", description="Code required to open the envelope.")
    tabs: Dict[str, List[Tab]] = Field(default_factory=dict, description="Per-role tabs added when filling the role.")
    email_notification: Dict[str, str] = Field(default_factory=dict, description="Per-role email overrides.")


class Template(BaseModel):
    """A reusable envelope template."""
    template_id: str = Field(default="", description="GUID identifying the template.")
    name: str = Field(default="", description="Template name.")
    description: str = Field(default="", description="Template description.")
    shared: str = Field(default="false", description="true/false sharing flag.")
    folder_id: str = Field(default="", description="Folder containing the template.")
    documents: List[Document] = Field(default_factory=list, description="Documents embedded in the template.")
    recipients: List[Recipient] = Field(default_factory=list, description="Recipients with role_name values that must be filled by template_roles.")
    envelope: Dict[str, object] = Field(default_factory=dict, description="Embedded envelope definition including pre-placed tabs.")
    created: str = Field(default="", description="Creation timestamp.")
    last_modified: str = Field(default="", description="Last modification timestamp.")


class Party(BaseModel):
    """A contracting party of an agreement."""
    name: str = Field(default="", description="Party name.")
    role: str = Field(default="", description="Party role, e.g. Provider or Customer.")


class Provision(BaseModel):
    """An AI-extracted agreement provision."""
    name: str = Field(default="", description="Provision name.")
    value: str = Field(default="", description="Provision value.")


class Agreement(BaseModel):
    """A post-signature agreement ingested into the repository."""
    agreement_id: str = Field(default="", description="ID used in /agreements/{agreement_id}.")
    name: str = Field(default="", description="Agreement title.")
    type: str = Field(default="", description="AI-extracted agreement type, e.g. MSA.")
    status: str = Field(default="", description="Agreement repository status, e.g. COMPLETE.")
    effective_date: str = Field(default="", description="Effective date; equals the source envelope completed_datetime.")
    expiration_date: str = Field(default="", description="AI-extracted expiration date.")
    renewal_date: str = Field(default="", description="AI-extracted renewal date, equal to effective_date plus 12 months for the MSA.")
    language: str = Field(default="", description="Document language.")
    parties: List[Party] = Field(default_factory=list, description="Contracting parties.")
    provisions: List[Provision] = Field(default_factory=list, description="Key provisions.")
    source_envelope_id: str = Field(default="", description="The eSignature envelope that produced this agreement.")


class EpisodeEvent(BaseModel):
    """A Connect-style event logged in the episode."""
    event_type: str = Field(default="", description="Sent, Delivered, Completed, Declined, Voided, AuthenticationFailed, or AutoResponded.")
    envelope_id: str = Field(default="", description="Envelope the event belongs to.")
    recipient_id: str = Field(default="", description="Recipient the event belongs to (empty for envelope events).")
    timestamp: str = Field(default="", description="ISO 8601 event time.")


class Envelope(BaseModel):
    """The container of a signing transaction."""
    envelope_id: str = Field(default="", description="Immutable GUID identifying the envelope.")
    envelope_uri: str = Field(default="", description="Read-only URI to retrieve this envelope.")
    status: str = Field(default="created", description="created, sent, delivered, signed, completed, declined, voided, deleted, timedout, processing, template, or correct.")
    status_changed_datetime: str = Field(default="", description="ISO 8601 timestamp of the last status change.")
    email_subject: str = Field(default="", description="Subject of the notification email.")
    email_blurb: str = Field(default="", description="Body of the notification email.")
    created_datetime: str = Field(default="", description="ISO 8601 timestamp when the envelope was created.")
    sent_datetime: str = Field(default="", description="ISO 8601 timestamp when the envelope was sent.")
    delivered_datetime: str = Field(default="", description="ISO 8601 timestamp when all recipients viewed the documents.")
    completed_datetime: str = Field(default="", description="ISO 8601 timestamp when all recipients completed; sets the agreement effective_date.")
    voided_datetime: str = Field(default="", description="ISO 8601 timestamp when the envelope was voided.")
    voided_reason: str = Field(default="", description="Reason supplied when voiding, or literally Expired.")
    declined_datetime: str = Field(default="", description="ISO 8601 timestamp when a recipient declined.")
    sender: Dict[str, str] = Field(default_factory=dict, description="Sender identity: user_name, email, user_id, account_id.")
    recipients: EnvelopeRecipients = Field(default_factory=EnvelopeRecipients, description="Recipient collections grouped by type.")
    documents: List[Document] = Field(default_factory=list, description="Documents attached to the envelope.")
    custom_fields: CustomFields = Field(default_factory=CustomFields, description="Envelope-level custom fields.")
    notification: Notification = Field(default_factory=Notification, description="Effective reminder and expiration settings.")
    purge_state: str = Field(default="unpurged", description="unpurged, documents_queued, documents_dequeued, documents_purged, documents_and_metadata_queued, or documents_and_metadata_purged.")
    brand_id: str = Field(default="", description="Brand applied to the envelope.")
    certificate_uri: str = Field(default="", description="Read-only URI for the Certificate of Completion.")
    signing_location: str = Field(default="online", description="inPerson or online.")
    expire_enabled: str = Field(default="false", description="true/false; whether expiration is enabled.")
    expire_datetime: str = Field(default="", description="ISO 8601 timestamp when the envelope expires.")
    expire_after: str = Field(default="", description="Integer-string days the envelope is active.")
    auto_navigation: str = Field(default="true", description="true/false; auto-navigate recipients through tabs.")
    envelope_id_stamping: str = Field(default="true", description="true/false; whether the envelope ID is stamped in margins.")
    allow_markup: str = Field(default="false", description="true/false feature toggle.")
    allow_reassign: str = Field(default="false", description="true/false feature toggle.")
    message_lock: str = Field(default="false", description="true/false feature toggle.")
    recipients_lock: str = Field(default="false", description="true/false feature toggle.")
    enforce_signer_visibility: str = Field(default="false", description="true/false feature toggle.")
    enable_wet_sign: str = Field(default="true", description="true/false feature toggle.")
    is21_cfr_part11: str = Field(default="false", description="true/false feature toggle.")
    is_signature_provider_envelope: str = Field(default="false", description="true/false feature toggle.")
    initial_sent_datetime: str = Field(default="", description="ISO 8601 timestamp of the initial send.")
    last_modified_datetime: str = Field(default="", description="ISO 8601 timestamp of the last modification.")
    transaction_id: str = Field(default="", description="Sender-generated idempotency id.")
    template_id: str = Field(default="", description="Template the envelope was created from.")
    recipient_views: Dict[str, Dict[str, str]] = Field(default_factory=dict, description="Issued recipient-view URLs with expiry.")
    audit_events: List[EnvelopeAuditEvent] = Field(default_factory=list, description="Chronological audit events.")


class SignatureFlowState(BaseModel):
    """Top-level simulation state."""
    is_active: bool = Field(default=True, description="Whether the episode is still winnable; false after a win or loss.")
    total_calls: int = Field(default=0, ge=0, description="Running count of API/simulation tool calls; capped at 150.")
    current_datetime: str = Field(default="2025-06-01T00:00:00Z", description="Current simulated clock time, ISO 8601.")
    phase: str = Field(default="execute", description="execute while the MSA envelope is being signed; post_signature after MSA completion.")
    account_id: str = Field(default="3f3a5f6e-8d1c-4b2a-9e77-5c1f8d2a7b44", description="GUID account id.")
    account_defaults: NotificationDefaults = Field(default_factory=NotificationDefaults, description="Hidden account notification defaults.")
    correction_count: int = Field(default=0, ge=0, description="Number of corrections performed; more than 4 is a quality penalty.")
    completed_envelopes: List[str] = Field(default_factory=list, description="Envelope IDs that have completed.")
    renewal_deadline: str = Field(default="", description="ISO 8601 timestamp by which the renewal envelope must complete.")
    episode_events: List[EpisodeEvent] = Field(default_factory=list, description="Connect-style event log.")
    envelopes: Dict[str, Envelope] = Field(default_factory=dict, description="Envelopes keyed by envelope_id.")
    templates: Dict[str, Template] = Field(default_factory=dict, description="Templates keyed by template_id.")
    agreements: Dict[str, Agreement] = Field(default_factory=dict, description="Agreements keyed by agreement_id.")
    envelope_counter: int = Field(default=0, ge=0, description="Internal counter for deterministic envelope ids.")
    agreement_counter: int = Field(default=0, ge=0, description="Internal counter for deterministic agreement ids.")
    tab_counter: int = Field(default=0, ge=0, description="Internal counter for deterministic tab ids.")


DATABASE_SCHEMA = [
    ErrorDetails, IdLookupResult, RecipientAuthenticationStatus, Tab, Recipient, EnvelopeRecipients,
    Document, EnvelopeCustomField, CustomFields, Reminders, Expirations, Notification,
    NotificationDefaults, AuditEventField, EnvelopeAuditEvent, TemplateRole, Template, Party,
    Provision, Agreement, EpisodeEvent, Envelope, SignatureFlowState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class SignatureFlow:
    """DocuSign eSignature + Agreement Manager simulation environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SignatureFlowState(**config)
        self._seed_templates()

    # -- seeding ------------------------------------------------------------
    def _seed_templates(self):
        if self.config.templates:
            return
        msa_doc = Document(
            document_id="1", name="MSA.pdf", file_extension="pdf", order="1", pages="12",
            anchors=["CS_SIGN_1", "ACME_SIGN_1", "ACME_INITIAL_PG3", "ACME_COMPANY",
                     "EFFECTIVE_DATE", "RENEWAL_NOTICE_DAYS"],
        )
        tpl_msa = Template(
            template_id="tpl_msa_001",
            name="MSA CloudServe–Acme",
            description="MSA between CloudServe Inc. and Acme Corp.",
            shared="false",
            documents=[msa_doc],
            recipients=[
                Recipient(
                    recipient_id="1", name="", email="", routing_order="1", role_name="Provider_Signer",
                    recipient_type="signer",
                    tabs={"sign_here_tabs": [
                        Tab(tab_label="CS_SIGN_1", document_id="1", page_number="1", recipient_id="1",
                            anchor_string="CS_SIGN_1", required="true", tab_order="1"),
                    ]},
                ),
                Recipient(
                    recipient_id="2", name="", email="", routing_order="2", role_name="Client_Signer",
                    recipient_type="signer",
                    tabs={
                        "sign_here_tabs": [
                            Tab(tab_label="ACME_SIGN_1", document_id="1", page_number="1", recipient_id="2",
                                anchor_string="ACME_SIGN_1", required="true", tab_order="1"),
                            Tab(tab_label="BROKEN_ANCHOR_PG5", document_id="1", page_number="5", recipient_id="2",
                                anchor_string="BROKEN_ANCHOR_PG5", required="true", tab_order="2"),
                        ],
                        "initial_here_tabs": [
                            Tab(tab_label="ACME_INITIAL_PG3", document_id="1", page_number="3", recipient_id="2",
                                anchor_string="ACME_INITIAL_PG3", required="true", tab_order="3"),
                        ],
                        "text_tabs": [
                            Tab(tab_label="ACME_COMPANY", document_id="1", page_number="1", recipient_id="2",
                                anchor_string="ACME_COMPANY", required="true", sender_required="true", tab_order="4"),
                        ],
                        "date_signed_tabs": [
                            Tab(tab_label="EFFECTIVE_DATE", document_id="1", page_number="1", recipient_id="2",
                                anchor_string="EFFECTIVE_DATE", required="true", tab_order="5"),
                        ],
                        "number_tabs": [
                            Tab(tab_label="RENEWAL_NOTICE_DAYS", document_id="1", page_number="4", recipient_id="2",
                                anchor_string="RENEWAL_NOTICE_DAYS", required="true", tab_order="6"),
                        ],
                    },
                ),
                Recipient(
                    recipient_id="3", name="", email="", routing_order="2", role_name="Client_CertifiedDelivery",
                    recipient_type="certifiedDelivery", tabs={},
                ),
                Recipient(
                    recipient_id="4", name="", email="", routing_order="3", role_name="Client_CC",
                    recipient_type="carbonCopy", tabs={},
                ),
            ],
            created="2025-05-01T00:00:00Z",
            last_modified="2025-05-01T00:00:00Z",
        )
        renewal_doc = Document(
            document_id="1", name="Renewal.pdf", file_extension="pdf", order="1", pages="2",
            anchors=["CS_SIGN_1", "ACME_SIGN_1"],
        )
        tpl_renewal = Template(
            template_id="tpl_renewal_002",
            name="MSA Renewal",
            description="One-year renewal of the CloudServe–Acme MSA.",
            shared="false",
            documents=[renewal_doc],
            recipients=[
                Recipient(
                    recipient_id="1", name="", email="", routing_order="1", role_name="Provider_Signer",
                    recipient_type="signer",
                    tabs={"sign_here_tabs": [
                        Tab(tab_label="CS_SIGN_1", document_id="1", page_number="1", recipient_id="1",
                            anchor_string="CS_SIGN_1", required="true", tab_order="1"),
                    ]},
                ),
                Recipient(
                    recipient_id="2", name="", email="", routing_order="2", role_name="Client_Signer",
                    recipient_type="signer",
                    tabs={"sign_here_tabs": [
                        Tab(tab_label="ACME_SIGN_1", document_id="1", page_number="1", recipient_id="2",
                            anchor_string="ACME_SIGN_1", required="true", tab_order="1"),
                    ]},
                ),
            ],
            created="2025-05-01T00:00:00Z",
            last_modified="2025-05-01T00:00:00Z",
        )
        self.config.templates["tpl_msa_001"] = tpl_msa
        self.config.templates["tpl_renewal_002"] = tpl_renewal

    # -- time / id helpers -------------------------------------------------
    def _now(self):
        return self._parse(self.config.current_datetime)

    def _parse(self, s):
        if not s:
            return None
        return datetime.fromisoformat(s.replace("Z", "+00:00"))

    def _fmt(self, dt):
        if dt is None:
            return ""
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _add_months(self, dt, months):
        month = dt.month - 1 + months
        year = dt.year + month // 12
        month = month % 12 + 1
        day = min(dt.day, 28)
        return dt.replace(year=year, month=month, day=day)

    def _guid(self, seed):
        h = hashlib.md5(seed.encode("utf-8")).hexdigest()
        return f"{h[0:8]}-{h[8:12]}-4{h[13:16]}-{h[16:20]}-{h[20:32]}"

    def _error(self, code, message):
        return {"errorCode": code, "message": message}

    def _bump(self):
        if self.config.total_calls >= 150:
            return False
        self.config.total_calls += 1
        return True

    # -- recipient/document collection helpers ------------------------------
    def _recipient_collections(self, recips):
        return [recips.signers, recips.carbon_copies, recips.certified_deliveries,
                recips.in_person_signers, recips.agents, recips.editors,
                recips.intermediaries, recips.witnesses, recips.seals]

    def _all_recipients(self, env):
        out = []
        for coll in self._recipient_collections(env.recipients):
            out.extend(coll)
        return out

    def _find_recipient(self, env, recipient_id):
        rid = str(recipient_id)
        for r in self._all_recipients(env):
            if r.recipient_id == rid:
                return r
        return None

    def _find_doc(self, env, document_id):
        did = str(document_id)
        for d in env.documents:
            if d.document_id == did:
                return d
        return None

    def _assign_guids(self, env):
        for r in self._all_recipients(env):
            if not r.recipient_id_guid:
                r.recipient_id_guid = self._guid("recipient:" + env.envelope_id + ":" + r.recipient_id)

    def _persona(self, r):
        email = (r.email or "").strip().lower()
        if email == "jordan.chen@cloudserve.example":
            return "jordan"
        if email == "priya.sharma@acme.example":
            return "priya"
        if email == "legal-ops@acme.example":
            return "legal_ops"
        if email == "alex.rivera@acme.example":
            return "alex"
        return "generic"

    def _persona_delay(self, r):
        p = self._persona(r)
        if p == "jordan":
            return 1
        if p == "priya":
            return 2
        return 0

    def _id_check_fails(self, r):
        if r.require_id_lookup != "true":
            return False
        if r.id_check_configuration_name != "ID Check $":
            return False
        info = r.id_check_information_input or {}
        for key in ("ssn4_information_input", "ssn4InformationInput"):
            for item in info.get(key, []) or []:
                if isinstance(item, dict):
                    val = str(item.get("ssn4", item.get("value", "")))
                    if val == "8891":
                        return False
        return True

    # -- event / audit helpers ----------------------------------------------
    def _fire(self, events, event_type, envelope_id, recipient_id, timestamp):
        ev = EpisodeEvent(event_type=event_type, envelope_id=envelope_id,
                           recipient_id=recipient_id, timestamp=timestamp)
        self.config.episode_events.append(ev)
        if events is not None:
            events.append({"eventType": event_type, "envelopeId": envelope_id,
                           "recipientId": recipient_id, "timestamp": timestamp})

    def _add_audit(self, env, name, value, original_value=""):
        env.audit_events.append(EnvelopeAuditEvent(
            event_fields=[AuditEventField(name=name, value=value, original_value=original_value)]))

    def _has_audit(self, env, name):
        return any(f.name == name for ev in env.audit_events for f in ev.event_fields)

    # -- parsing helpers ------------------------------------------------------
    def _parse_document(self, item):
        d = _snake_dict_keys(item)
        return Document(
            document_id=str(d.get("document_id", "1")),
            name=d.get("name", ""),
            file_extension=d.get("file_extension", "pdf"),
            document_base64=d.get("document_base64", ""),
            remote_url=d.get("remote_url", ""),
            order=d.get("order", "1"),
            pages=d.get("pages", ""),
            display=d.get("display", "inline"),
            include_in_download=d.get("include_in_download", "true"),
            transform_pdf_fields=d.get("transform_pdf_fields", "false"),
            document_fields=d.get("document_fields", []) or [],
            signer_must_acknowledge=d.get("signer_must_acknowledge", ""),
            authoritative_copy=bool(d.get("authoritative_copy", False)),
            anchors=d.get("anchors", []) or [],
        )

    def _parse_tab(self, item, recipient_id, document_id):
        d = _snake_dict_keys(item)
        t = Tab(
            tab_label=d.get("tab_label", ""),
            document_id=str(d.get("document_id", document_id)),
            page_number=str(d.get("page_number", "1")),
            recipient_id=str(d.get("recipient_id", recipient_id)),
            x_position=d.get("x_position", ""),
            y_position=d.get("y_position", ""),
            anchor_string=d.get("anchor_string", ""),
            anchor_x_offset=d.get("anchor_x_offset", ""),
            anchor_y_offset=d.get("anchor_y_offset", ""),
            anchor_units=d.get("anchor_units", "pixels"),
            anchor_ignore_if_not_present=d.get("anchor_ignore_if_not_present", "false"),
            required=d.get("required", "false"),
            locked=d.get("locked", "false"),
            value=d.get("value", ""),
            optional=d.get("optional", "false"),
            scale_value=d.get("scale_value", "1"),
            tab_order=d.get("tab_order", ""),
            conditional_parent_label=d.get("conditional_parent_label", ""),
            conditional_parent_value=d.get("conditional_parent_value", ""),
            font=d.get("font", ""),
            font_size=d.get("font_size", ""),
            font_color=d.get("font_color", ""),
            bold=d.get("bold", "false"),
            italic=d.get("italic", "false"),
            underline=d.get("underline", "false"),
            template_locked=d.get("template_locked", "false"),
            template_required=d.get("template_required", "false"),
            sender_required=d.get("sender_required", "false"),
            tab_id=d.get("tab_id", ""),
        )
        if d.get("error_details"):
            ed = d["error_details"]
            t.error_details = ErrorDetails(error_code=ed.get("error_code", ed.get("errorCode", "")),
                                           message=ed.get("message", ""))
        return t

    def _parse_tabs(self, tabs_dict, recipient_id, document_id):
        result = {}
        d = _snake_dict_keys(tabs_dict) if tabs_dict else {}
        for key, val in d.items():
            if key in TAB_COLLECTION_KEYS:
                result[key] = [self._parse_tab(x, recipient_id, document_id) for x in (val or [])]
        return result

    def _parse_recipient(self, item):
        d = _snake_dict_keys(item)
        r = Recipient(
            recipient_id=str(d.get("recipient_id", "")),
            recipient_id_guid=d.get("recipient_id_guid", ""),
            name=d.get("name", ""),
            email=d.get("email", ""),
            routing_order=str(d.get("routing_order", "1")),
            role_name=d.get("role_name", ""),
            client_user_id=d.get("client_user_id", ""),
            status=d.get("status", "created"),
            signed_datetime=d.get("signed_datetime", ""),
            delivered_datetime=d.get("delivered_datetime", ""),
            declined_datetime=d.get("declined_datetime", ""),
            declined_reason=d.get("declined_reason", ""),
            access_code=d.get("access_code", ""),
            require_id_lookup=d.get("require_id_lookup", "false"),
            id_check_configuration_name=d.get("id_check_configuration_name", ""),
            note=d.get("note", ""),
            email_notification=d.get("email_notification", {}) or {},
            template_locked=d.get("template_locked", "false"),
            template_required=d.get("template_required", "false"),
        )
        if d.get("phone_authentication"):
            r.phone_authentication = d["phone_authentication"]
        if d.get("sms_authentication"):
            r.sms_authentication = d["sms_authentication"]
        if d.get("id_check_information_input"):
            r.id_check_information_input = d["id_check_information_input"]
        rid = r.recipient_id
        if d.get("tabs"):
            r.tabs = self._parse_tabs(d["tabs"], rid, "1")
        return r

    def _parse_recipients(self, recipients_dict):
        result = EnvelopeRecipients()
        d = _snake_dict_keys(recipients_dict) if recipients_dict else {}
        for key, coll_name in RECIPIENT_COLLECTION_MAP.items():
            for item in d.get(key, []) or []:
                r = self._parse_recipient(item)
                r.recipient_type = TYPE_BY_COLLECTION[coll_name]
                getattr(result, coll_name).append(r)
        return result

    def _parse_custom_fields(self, custom_fields_input):
        result = CustomFields()
        if not custom_fields_input:
            return result
        d = _snake_dict_keys(custom_fields_input)
        for i, item in enumerate(d.get("text_custom_fields", []) or []):
            fd = _snake_dict_keys(item)
            result.text_custom_fields.append(EnvelopeCustomField(
                field_id=str(fd.get("field_id", str(i + 1))),
                name=fd.get("name", ""),
                value=fd.get("value", ""),
                required=fd.get("required", "false"),
                show=fd.get("show", "false"),
            ))
        for i, item in enumerate(d.get("list_custom_fields", []) or []):
            fd = _snake_dict_keys(item)
            result.list_custom_fields.append(EnvelopeCustomField(
                field_id=str(fd.get("field_id", str(i + 1))),
                name=fd.get("name", ""),
                value=fd.get("value", ""),
                required=fd.get("required", "false"),
                show=fd.get("show", "false"),
                list_items=fd.get("list_items", []) or [],
            ))
        return result

    def _resolve_notification(self, notification_input):
        ad = self.config.account_defaults
        if notification_input is None:
            return Notification(
                use_account_defaults="true",
                reminders=Reminders(reminder_enabled=ad.reminder_enabled,
                                    reminder_delay=ad.reminder_delay,
                                    reminder_frequency=ad.reminder_frequency),
                expirations=Expirations(expire_enabled=ad.expire_enabled,
                                        expire_after=ad.expire_after,
                                        expire_warn=ad.expire_warn),
            )
        d = _snake_dict_keys(notification_input)
        use_defaults = str(d.get("use_account_defaults", "true")).lower() == "true"
        rem = _snake_dict_keys(d.get("reminders", {}) or {})
        exp = _snake_dict_keys(d.get("expirations", {}) or {})
        reminders = Reminders(
            reminder_enabled=str(rem.get("reminder_enabled", ad.reminder_enabled)),
            reminder_delay=int(rem.get("reminder_delay", ad.reminder_delay)),
            reminder_frequency=int(rem.get("reminder_frequency", ad.reminder_frequency)),
        )
        expirations = Expirations(
            expire_enabled=str(exp.get("expire_enabled", ad.expire_enabled)),
            expire_after=int(exp.get("expire_after", ad.expire_after)),
            expire_warn=int(exp.get("expire_warn", ad.expire_warn)),
        )
        return Notification(use_account_defaults="true" if use_defaults else "false",
                            reminders=reminders, expirations=expirations)

    def _apply_notification(self, env, notification_input):
        resolved = self._resolve_notification(notification_input)
        env.notification = resolved
        env.expire_enabled = resolved.expirations.expire_enabled
        env.expire_after = str(resolved.expirations.expire_after)
        if env.sent_datetime and resolved.expirations.expire_enabled == "true" and resolved.expirations.expire_after > 0:
            env.expire_datetime = self._fmt(self._parse(env.sent_datetime) + timedelta(days=resolved.expirations.expire_after))
        else:
            env.expire_datetime = ""
        env.last_modified_datetime = self._fmt(self._now())

    # -- tab placement --------------------------------------------------------
    def _place_tab(self, env, t):
        if t.anchor_string:
            doc = self._find_doc(env, t.document_id)
            anchors = doc.anchors if doc else []
            present = (not anchors) or (t.anchor_string in anchors)
            if not present:
                if t.anchor_ignore_if_not_present == "true":
                    return False
                t.tab_id = ""
                t.error_details = ErrorDetails(
                    error_code="ANCHOR_TAB_NOT_FOUND",
                    message="The anchor string was not found in the document.",
                )
                return True
        if not t.tab_id:
            self.config.tab_counter += 1
            t.tab_id = self._guid("tab:" + env.envelope_id + ":" + str(self.config.tab_counter))
        t.error_details = None
        return True

    def _place_all_tabs(self, env):
        for r in self._all_recipients(env):
            for key in list(r.tabs.keys()):
                kept = []
                for t in r.tabs[key]:
                    if self._place_tab(env, t):
                        kept.append(t)
                r.tabs[key] = kept
            placed = sum(1 for coll in r.tabs.values() for t in coll if t.error_details is None)
            r.total_tab_count = str(placed)

    def _fill_tabs(self, r, sign_time):
        for key, coll in r.tabs.items():
            for t in coll:
                if t.error_details is not None:
                    continue
                if key in {"date_signed_tabs"}:
                    t.value = self._fmt(sign_time)
                elif key in {"sign_here_tabs", "initial_here_tabs"}:
                    t.value = t.value or "signature"
                elif key in {"text_tabs", "number_tabs", "list_tabs", "checkbox_tabs",
                             "radio_group_tabs", "ssn_tabs", "zip_tabs", "company_tabs",
                             "title_tabs", "full_name_tabs", "email_tabs", "first_name_tabs",
                             "last_name_tabs"}:
                    if t.required == "true" and t.value == "" and t.sender_required != "true":
                        if t.tab_label == "RENEWAL_NOTICE_DAYS":
                            t.value = "60"
                        elif key in {"checkbox_tabs", "radio_group_tabs"}:
                            t.value = "on"
                        else:
                            t.value = "filled"

    def _signer_can_complete(self, r):
        for coll in r.tabs.values():
            for t in coll:
                if t.error_details is not None:
                    continue
                if t.required == "true" and t.sender_required == "true" and t.value == "":
                    return False
        return True

    # -- template envelope construction ----------------------------------------
    def _build_from_template(self, env_id, tpl, provided_roles):
        result = EnvelopeRecipients()
        for tpl_r in tpl.recipients:
            role = None
            for tr in provided_roles:
                trd = _snake_dict_keys(tr) if isinstance(tr, dict) else {}
                if trd.get("role_name", "") == tpl_r.role_name:
                    role = trd
                    break
            if role is None:
                continue
            new_r = Recipient(**tpl_r.model_dump())
            new_r.name = role.get("name", "") or tpl_r.name
            new_r.email = role.get("email", "") or tpl_r.email
            if role.get("client_user_id"):
                new_r.client_user_id = role["client_user_id"]
            if role.get("routing_order"):
                new_r.routing_order = str(role["routing_order"])
            if role.get("access_code"):
                new_r.access_code = role["access_code"]
            if role.get("tabs"):
                merged = dict(new_r.tabs)
                extra = self._parse_tabs(role["tabs"], new_r.recipient_id, "1")
                for k, v in extra.items():
                    merged.setdefault(k, []).extend(v)
                new_r.tabs = merged
            new_r.recipient_id_guid = self._guid("recipient:" + env_id + ":" + new_r.recipient_id)
            new_r.status = "created"
            new_r.last_sent_datetime = ""
            new_r.reminders_sent = 0
            coll = COLLECTION_BY_TYPE.get(new_r.recipient_type, "signers")
            getattr(result, coll).append(new_r)
        return result

    # -- envelope lifecycle helpers ---------------------------------------------
    def _send_draft(self, env):
        now = self._now()
        env.status = "sent"
        env.sent_datetime = self._fmt(now)
        env.initial_sent_datetime = env.sent_datetime
        env.status_changed_datetime = env.sent_datetime
        env.expire_enabled = env.notification.expirations.expire_enabled
        env.expire_after = str(env.notification.expirations.expire_after)
        if env.notification.expirations.expire_enabled == "true" and env.notification.expirations.expire_after > 0:
            env.expire_datetime = self._fmt(now + timedelta(days=env.notification.expirations.expire_after))
        for r in self._all_recipients(env):
            if r.routing_order == "1":
                r.status = "sent"
                r.last_sent_datetime = env.sent_datetime
        self._place_all_tabs(env)
        self._fire([], "Sent", env.envelope_id, "", env.sent_datetime)
        for r in self._all_recipients(env):
            if r.status == "sent":
                self._fire([], "Sent", env.envelope_id, r.recipient_id, env.sent_datetime)
        self._add_audit(env, "Sent", env.sent_datetime, "Contracts Operations")
        env.last_modified_datetime = self._fmt(now)

    def _resend(self, env):
        now = self._now()
        for r in self._all_recipients(env):
            if r.status in {"completed", "signed", "declined"}:
                continue
            activation = self._activation_time(env, r)
            if activation is not None:
                r.status = "sent"
                r.last_sent_datetime = self._fmt(now)
                r.reminders_sent = 0
                self._fire([], "Sent", env.envelope_id, r.recipient_id, self._fmt(now))
            else:
                r.status = "created"
                r.last_sent_datetime = ""
                r.reminders_sent = 0

    def _activation_time(self, env, r):
        if r.routing_order == "1":
            if not env.sent_datetime:
                return None
            return self._parse(env.sent_datetime)
        lower = [r2 for r2 in self._all_recipients(env)
                 if int(r2.routing_order or "1") < int(r.routing_order or "1")]
        if not lower:
            return None
        if not all(r2.status in {"signed", "completed"} for r2 in lower):
            return None
        times = []
        for r2 in lower:
            t = self._parse(r2.signed_datetime) or self._parse(r2.delivered_datetime)
            if t:
                times.append(t)
        if not times:
            return None
        return max(times)

    def _process_expiration(self, env, old_dt, new_dt, events):
        exp = env.notification.expirations
        if exp.expire_enabled != "true" or not env.sent_datetime or exp.expire_after <= 0:
            return
        expiry = self._parse(env.sent_datetime) + timedelta(days=exp.expire_after)
        if exp.expire_warn > 0:
            warn_time = expiry - timedelta(days=exp.expire_warn)
            if not self._has_audit(env, "ExpiredWarning") and old_dt <= warn_time <= new_dt:
                self._add_audit(env, "ExpiredWarning", self._fmt(warn_time), "")
        if new_dt >= expiry:
            env.status = "voided"
            env.voided_reason = "Expired"
            env.voided_datetime = self._fmt(expiry)
            env.expire_datetime = self._fmt(expiry)
            env.status_changed_datetime = self._fmt(expiry)
            self._fire(events, "Voided", env.envelope_id, "", self._fmt(expiry))
            self._add_audit(env, "Voided", self._fmt(expiry), "System")

    def _process_reminders(self, env, old_dt, new_dt):
        rem = env.notification.reminders
        if rem.reminder_enabled != "true" or rem.reminder_delay <= 0:
            return
        for r in self._all_recipients(env):
            if r.status not in {"sent", "delivered"}:
                continue
            if not r.last_sent_datetime:
                continue
            first = self._parse(r.last_sent_datetime)
            k = r.reminders_sent
            while True:
                rt = first + timedelta(days=rem.reminder_delay + k * rem.reminder_frequency)
                if rt > new_dt:
                    break
                if rt >= old_dt:
                    self._add_audit(env, "ReminderSent", self._fmt(rt), r.name)
                r.reminders_sent += 1
                k += 1

    def _apply_delivery(self, env, r, delivery, events):
        r.delivered_datetime = self._fmt(delivery)
        persona = self._persona(r)
        if persona == "legal_ops":
            r.status = "autoresponded"
            self._fire(events, "AutoResponded", env.envelope_id, r.recipient_id, r.delivered_datetime)
            self._add_audit(env, "AutoResponded", r.delivered_datetime, r.name)
            return
        if persona == "priya" and self._id_check_fails(r):
            r.status = "authenticationFailed"
            r.recipient_authentication_status = RecipientAuthenticationStatus(
                id_lookup_result=IdLookupResult(
                    status="failed",
                    failure_description="ID Check did not pass. Expected SSN4 ending 8891.",
                ))
            self._fire(events, "AuthenticationFailed", env.envelope_id, r.recipient_id, r.delivered_datetime)
            self._add_audit(env, "AuthenticationFailed", r.delivered_datetime, r.name)
            return
        r.status = "delivered"
        self._fire(events, "Delivered", env.envelope_id, r.recipient_id, r.delivered_datetime)
        self._add_audit(env, "Viewed", r.delivered_datetime, r.name)
        if r.recipient_type in {"carbonCopy", "certifiedDelivery"}:
            r.status = "completed"
            self._fire(events, "Completed", env.envelope_id, r.recipient_id, r.delivered_datetime)
            self._add_audit(env, "Completed", r.delivered_datetime, r.name)

    def _apply_signing(self, env, r, sign_time, events):
        if not self._signer_can_complete(r):
            return
        r.status = "signed"
        r.signed_datetime = self._fmt(sign_time)
        self._fill_tabs(r, sign_time)
        self._add_audit(env, "Signed", r.signed_datetime, r.name)

    def _process_recipients(self, env, old_dt, new_dt, events):
        recipients = sorted(self._all_recipients(env),
                            key=lambda r: (int(r.routing_order or "1"), r.recipient_id))
        changed = True
        while changed:
            changed = False
            for r in recipients:
                if env.status == "voided":
                    return
                if r.status in {"completed", "declined", "authenticationFailed", "autoresponded"}:
                    continue
                activation = self._activation_time(env, r)
                if activation is None:
                    continue
                if r.status == "created":
                    if activation <= new_dt:
                        r.status = "sent"
                        r.last_sent_datetime = self._fmt(activation)
                        self._fire(events, "Sent", env.envelope_id, r.recipient_id, r.last_sent_datetime)
                        self._add_audit(env, "Sent", r.last_sent_datetime, r.name)
                        changed = True
                if r.status == "sent":
                    base = self._parse(r.last_sent_datetime) if r.last_sent_datetime else activation
                    delivery = base + timedelta(hours=1)
                    if new_dt >= delivery:
                        self._apply_delivery(env, r, delivery, events)
                        changed = True
                if r.status == "delivered":
                    delay = self._persona_delay(r)
                    sign_time = self._parse(r.delivered_datetime) + timedelta(days=delay)
                    if new_dt >= sign_time:
                        self._apply_signing(env, r, sign_time, events)
                        changed = True

    def _recompute_status(self, env, now_dt, events):
        recipients = self._all_recipients(env)
        if not recipients:
            return
        if env.status in {"voided", "declined"}:
            return
        if any(r.status == "declined" for r in recipients):
            if env.status != "declined":
                env.status = "declined"
                dt = self._fmt(now_dt)
                env.declined_datetime = dt
                env.status_changed_datetime = dt
                self._fire(events, "Declined", env.envelope_id, "", dt)
                self._add_audit(env, "Declined", dt, "")
            return
        signers_done = all(r.status in {"signed", "completed"} for r in recipients if r.recipient_type == "signer")
        others_done = all(r.status == "completed" for r in recipients if r.recipient_type != "signer")
        if signers_done and others_done:
            if env.status != "completed":
                env.status = "completed"
                times = []
                for r in recipients:
                    t = self._parse(r.signed_datetime) or self._parse(r.delivered_datetime)
                    if t:
                        times.append(t)
                completed_time = self._fmt(max(times)) if times else self._fmt(now_dt)
                env.completed_datetime = completed_time
                env.status_changed_datetime = completed_time
                for r in recipients:
                    if r.status == "signed":
                        r.status = "completed"
                self._fire(events, "Completed", env.envelope_id, "", completed_time)
                for r in recipients:
                    if r.recipient_type == "signer":
                        self._fire(events, "Completed", env.envelope_id, r.recipient_id, completed_time)
                self._add_audit(env, "Completed", completed_time, "")
                if env.envelope_id not in self.config.completed_envelopes:
                    self.config.completed_envelopes.append(env.envelope_id)
                self._on_envelope_completed(env)
            return
        if any(r.status == "signed" for r in recipients):
            if env.status != "signed":
                env.status = "signed"
                env.status_changed_datetime = self._fmt(now_dt)
            return
        if all(r.status in {"delivered", "signed", "completed"} for r in recipients):
            if env.status != "delivered":
                env.status = "delivered"
                dt = self._fmt(now_dt)
                env.delivered_datetime = dt
                env.status_changed_datetime = dt
                self._fire(events, "Delivered", env.envelope_id, "", dt)
            return
        if env.status != "sent":
            env.status = "sent"
            env.status_changed_datetime = self._fmt(now_dt)

    def _process_envelope(self, env, old_dt, new_dt, events):
        if env.status in {"created", "completed", "declined", "voided", "deleted", "timedout",
                          "processing", "template", "correct"}:
            return
        self._process_expiration(env, old_dt, new_dt, events)
        if env.status == "voided":
            return
        self._process_reminders(env, old_dt, new_dt)
        self._process_recipients(env, old_dt, new_dt, events)
        self._recompute_status(env, new_dt, events)

    # -- post-completion / evaluation ------------------------------------------
    def _on_envelope_completed(self, env):
        if env.template_id == "tpl_msa_001":
            self._ingest_msa(env)
        elif env.template_id == "tpl_renewal_002":
            if self.config.renewal_deadline and env.completed_datetime > self.config.renewal_deadline:
                self.config.is_active = False

    def _ingest_msa(self, env):
        if self.config.phase != "post_signature":
            self.config.phase = "post_signature"
        for a in self.config.agreements.values():
            if a.source_envelope_id == env.envelope_id:
                self.config.renewal_deadline = a.renewal_date
                return
        self.config.agreement_counter += 1
        agr_id = "agr_" + self._guid("agreement:" + env.envelope_id + ":" + str(self.config.agreement_counter)).replace("-", "")[:12]
        effective = self._parse(env.completed_datetime)
        renewal = self._add_months(effective, 12)
        agr = Agreement(
            agreement_id=agr_id,
            name="MSA CloudServe Inc. – Acme Corp. (CS-2025-001)",
            type="MSA",
            status="COMPLETE",
            effective_date=self._fmt(effective),
            expiration_date=self._fmt(renewal),
            renewal_date=self._fmt(renewal),
            language="en",
            parties=[Party(name="CloudServe Inc.", role="Provider"),
                     Party(name="Acme Corp.", role="Customer")],
            provisions=[Provision(name="auto_renewal", value="true"),
                        Provision(name="notice_period_days", value="60"),
                        Provision(name="liability_cap", value="500000"),
                        Provision(name="governing_law", value="California")],
            source_envelope_id=env.envelope_id,
        )
        self.config.agreements[agr.agreement_id] = agr
        self.config.renewal_deadline = agr.renewal_date

    def _msa_envelope(self):
        for env in self.config.envelopes.values():
            if env.template_id == "tpl_msa_001" and env.status == "completed":
                return env
        return None

    def _renewal_completed(self):
        for env in self.config.envelopes.values():
            if env.template_id == "tpl_renewal_002" and env.status == "completed":
                return True
        return False

    def _win_conditions_met(self):
        if self.config.phase != "post_signature":
            return False
        msa = self._msa_envelope()
        if msa is None:
            return False
        for r in self._all_recipients(msa):
            if r.status in {"declined", "authenticationFailed"}:
                return False
        for r in self._all_recipients(msa):
            for coll in r.tabs.values():
                for t in coll:
                    if t.error_details is not None:
                        return False
        renewal = None
        for env in self.config.envelopes.values():
            if env.template_id == "tpl_renewal_002" and env.status == "completed":
                renewal = env
                break
        if renewal is None:
            return False
        if self.config.renewal_deadline and renewal.completed_datetime > self.config.renewal_deadline:
            return False
        return True

    def _evaluate(self):
        if not self.config.is_active:
            return
        if self.config.total_calls >= 150:
            self.config.is_active = False
            return
        if self._now() > self._parse(HORIZON):
            self.config.is_active = False
            return
        if self.config.phase == "post_signature" and self.config.renewal_deadline:
            if self._now() > self._parse(self.config.renewal_deadline) and not self._renewal_completed():
                self.config.is_active = False
                return
        if self._win_conditions_met():
            self.config.is_active = False

    # -- output shaping ----------------------------------------------------------
    def _tab_to_output(self, t):
        d = {
            "tabId": t.tab_id,
            "tabLabel": t.tab_label,
            "documentId": t.document_id,
            "pageNumber": t.page_number,
            "recipientId": t.recipient_id,
            "xPosition": t.x_position,
            "yPosition": t.y_position,
            "anchorString": t.anchor_string,
            "anchorXOffset": t.anchor_x_offset,
            "anchorYOffset": t.anchor_y_offset,
            "anchorUnits": t.anchor_units,
            "anchorIgnoreIfNotPresent": t.anchor_ignore_if_not_present,
            "required": t.required,
            "locked": t.locked,
            "value": t.value,
            "optional": t.optional,
            "scaleValue": t.scale_value,
            "tabOrder": t.tab_order,
            "senderRequired": t.sender_required,
        }
        if t.error_details is not None:
            d["errorDetails"] = {"errorCode": t.error_details.error_code,
                                 "message": t.error_details.message}
        return d

    def _tabs_to_output(self, tabs):
        return {_camel(key): [self._tab_to_output(t) for t in coll]
                for key, coll in tabs.items() if coll}

    def _recipient_to_output(self, r, include_tabs="false"):
        d = {
            "recipientId": r.recipient_id,
            "recipientIdGuid": r.recipient_id_guid,
            "name": r.name,
            "email": r.email,
            "routingOrder": r.routing_order,
            "status": r.status,
            "signedDateTime": r.signed_datetime,
            "deliveredDateTime": r.delivered_datetime,
            "declinedDateTime": r.declined_datetime,
            "declinedReason": r.declined_reason,
            "roleName": r.role_name,
            "clientUserId": r.client_user_id,
            "totalTabCount": r.total_tab_count,
            "requireIdLookup": r.require_id_lookup,
            "idCheckConfigurationName": r.id_check_configuration_name,
        }
        if r.id_check_information_input:
            d["idCheckInformationInput"] = r.id_check_information_input
        if r.recipient_authentication_status is not None:
            idr = r.recipient_authentication_status.id_lookup_result
            if idr is not None:
                d["recipientAuthenticationStatus"] = {
                    "idLookupResult": {"status": idr.status, "failureDescription": idr.failure_description}}
            else:
                d["recipientAuthenticationStatus"] = {"idLookupResult": None}
        if include_tabs == "true":
            d["tabs"] = self._tabs_to_output(r.tabs)
        return d

    def _recipients_to_output(self, env, include_tabs="false"):
        result = {}
        for key, coll_name in RECIPIENT_COLLECTION_MAP.items():
            result[_camel(coll_name)] = [self._recipient_to_output(r, include_tabs)
                                         for r in getattr(env.recipients, coll_name)]
        result["currentRoutingOrder"] = self._current_routing_order(env)
        result["recipientCount"] = str(len(self._all_recipients(env)))
        return result

    def _current_routing_order(self, env):
        orders = [int(r.routing_order or "1") for r in self._all_recipients(env) if r.status != "completed"]
        if not orders:
            all_orders = [int(r.routing_order or "1") for r in self._all_recipients(env)]
            return str(max(all_orders)) if all_orders else "1"
        return str(min(orders))

    def _custom_fields_to_output(self, cf):
        return {
            "textCustomFields": [
                {"fieldId": f.field_id, "name": f.name, "value": f.value,
                 "required": f.required, "show": f.show}
                for f in cf.text_custom_fields],
            "listCustomFields": [
                {"fieldId": f.field_id, "name": f.name, "value": f.value,
                 "required": f.required, "show": f.show, "listItems": f.list_items}
                for f in cf.list_custom_fields],
        }

    def _notification_output(self, n):
        return {
            "useAccountDefaults": n.use_account_defaults,
            "reminders": {"reminderEnabled": n.reminders.reminder_enabled,
                          "reminderDelay": n.reminders.reminder_delay,
                          "reminderFrequency": n.reminders.reminder_frequency},
            "expirations": {"expireEnabled": n.expirations.expire_enabled,
                            "expireAfter": n.expirations.expire_after,
                            "expireWarn": n.expirations.expire_warn},
        }

    def _document_to_output(self, env, d):
        return {
            "documentId": d.document_id,
            "name": d.name,
            "type": d.file_extension,
            "uri": f"/envelopes/{env.envelope_id}/documents/{d.document_id}",
            "order": d.order,
            "pages": d.pages,
            "size": "0",
        }

    def _envelope_summary_for_list(self, e):
        eid = e.envelope_id
        return {
            "envelopeId": eid,
            "status": e.status,
            "statusChangedDateTime": e.status_changed_datetime,
            "envelopeUri": e.envelope_uri,
            "certificateUri": f"/envelopes/{eid}/documents/certificate",
            "customFieldsUri": f"/envelopes/{eid}/custom_fields",
            "documentsUri": f"/envelopes/{eid}/documents",
            "documentsCombinedUri": f"/envelopes/{eid}/documents/combined",
            "notificationUri": f"/envelopes/{eid}/notification",
            "recipientsUri": f"/envelopes/{eid}/recipients",
            "templatesUri": f"/envelopes/{eid}/templates",
        }

    def _agreement_to_output(self, a):
        return {
            "agreementId": a.agreement_id,
            "name": a.name,
            "type": a.type,
            "status": a.status,
            "effectiveDate": a.effective_date,
            "expirationDate": a.expiration_date,
            "renewalDate": a.renewal_date,
            "language": a.language,
            "parties": [{"name": p.name, "role": p.role} for p in a.parties],
            "provisions": [{"name": p.name, "value": p.value} for p in a.provisions],
            "sourceEnvelopeId": a.source_envelope_id,
        }

    def _envelope_update_summary(self, env, recipient_results=None, tab_results=None):
        return {
            "envelopeId": env.envelope_id,
            "recipientUpdateResults": recipient_results or [],
            "tabUpdateResults": tab_results or {},
        }

    # -- tools ----------------------------------------------------------------
    @tool
    def create_envelope(self, status: Optional[str] = "created", email_subject: Optional[str] = None,
                        email_blurb: Optional[str] = None, documents: Optional[list] = None,
                        recipients: Optional[dict] = None, template_id: Optional[str] = None,
                        template_roles: Optional[list] = None, notification: Optional[dict] = None,
                        custom_fields: Optional[dict] = None, brand_id: Optional[str] = None,
                        envelope_id_stamping: Optional[str] = None,
                        event_notification: Optional[dict] = None,
                        transaction_id: Optional[str] = None,
                        signing_location: Optional[str] = "online",
                        message_lock: Optional[str] = None) -> dict:
        """Create a new envelope as a draft or send it immediately.

        Args:
            status: 'created' for a draft or 'sent' to start the signing workflow.
            email_subject: Subject of the notification email (required when status=sent).
            email_blurb: Body of the notification email.
            documents: Array of Document objects.
            recipients: Recipients object grouped by type.
            template_id: Template to base the envelope on.
            template_roles: Array of TemplateRole objects filling the template roles.
            notification: Notification settings; account defaults apply when omitted.
            custom_fields: Envelope-level custom fields.
            brand_id: Brand to apply.
            envelope_id_stamping: true/false stamp envelope ID in margins.
            event_notification: Connect event notification configuration.
            transaction_id: Sender-generated idempotency id.
            signing_location: inPerson or online.
            message_lock: true/false lock the email message.

        Returns:
            EnvelopeSummary on success, or an ErrorDetails body on refusal.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        if status not in ("created", "sent"):
            return self._error("INVALID_STATUS", "Status must be 'created' or 'sent'.")
        if signing_location not in ("inPerson", "online"):
            return self._error("INVALID_SIGNING_LOCATION", "signing_location must be 'inPerson' or 'online'.")

        now = self._now()
        self.config.envelope_counter += 1
        envelope_id = self._guid("envelope:" + str(self.config.envelope_counter))

        env = Envelope()
        env.envelope_id = envelope_id
        env.envelope_uri = f"/envelopes/{envelope_id}"
        env.status = "created"
        env.created_datetime = self._fmt(now)
        env.status_changed_datetime = self._fmt(now)
        env.email_subject = email_subject or ""
        env.email_blurb = email_blurb or ""
        env.sender = {
            "user_name": "Contracts Operations",
            "email": "ops@cloudserve.example",
            "user_id": self._guid("user:contracts"),
            "account_id": self.config.account_id,
        }
        env.signing_location = signing_location
        env.envelope_id_stamping = envelope_id_stamping or "true"
        env.brand_id = brand_id or ""
        env.transaction_id = transaction_id or ""
        env.message_lock = message_lock or "false"
        env.template_id = template_id or ""
        env.notification = self._resolve_notification(notification)

        if template_id:
            tpl = self.config.templates.get(template_id)
            if tpl is None:
                return self._error("TEMPLATE_NOT_FOUND", f"The template '{template_id}' does not exist.")
            template_role_names = {r.role_name for r in tpl.recipients}
            provided_roles = template_roles or []
            provided_names = set()
            for tr in provided_roles:
                trd = _snake_dict_keys(tr) if isinstance(tr, dict) else {}
                rn = trd.get("role_name", "")
                provided_names.add(rn)
                if rn not in template_role_names:
                    return self._error("INVALID_ROLE_NAME",
                                       f"The role name '{rn}' does not match any role in the template.")
            for rn in sorted(template_role_names):
                if rn not in provided_names:
                    return self._error("MISSING_ROLE", f"The role '{rn}' must have a recipient assigned.")
            if status == "sent" and not email_subject:
                return self._error("INVALID_REQUEST_BODY", "The emailSubject field is required when status is sent.")
            env.documents = [Document(**d.model_dump()) for d in tpl.documents]
            env.recipients = self._build_from_template(envelope_id, tpl, provided_roles)
        else:
            if status == "sent":
                if not email_subject:
                    return self._error("INVALID_REQUEST_BODY", "The emailSubject field is required when status is sent.")
                if not documents:
                    return self._error("INVALID_REQUEST_BODY", "At least one document is required when status is sent.")
                if not recipients:
                    return self._error("INVALID_REQUEST_BODY", "At least one recipient is required when status is sent.")
            env.documents = [self._parse_document(d) for d in (documents or [])]
            env.recipients = self._parse_recipients(recipients or {})

        env.custom_fields = self._parse_custom_fields(custom_fields)
        self._assign_guids(env)
        self._place_all_tabs(env)

        if status == "sent":
            env.status = "sent"
            env.sent_datetime = self._fmt(now)
            env.initial_sent_datetime = env.sent_datetime
            env.status_changed_datetime = env.sent_datetime
            env.expire_enabled = env.notification.expirations.expire_enabled
            env.expire_after = str(env.notification.expirations.expire_after)
            if env.notification.expirations.expire_enabled == "true" and env.notification.expirations.expire_after > 0:
                env.expire_datetime = self._fmt(now + timedelta(days=env.notification.expirations.expire_after))
            for r in self._all_recipients(env):
                if r.routing_order == "1":
                    r.status = "sent"
                    r.last_sent_datetime = env.sent_datetime
            self._fire([], "Sent", envelope_id, "", env.sent_datetime)
            for r in self._all_recipients(env):
                if r.status == "sent":
                    self._fire([], "Sent", envelope_id, r.recipient_id, env.sent_datetime)
            self._add_audit(env, "Sent", env.sent_datetime, "Contracts Operations")
        else:
            env.status = "created"

        self.config.envelopes[envelope_id] = env
        return {
            "envelopeId": envelope_id,
            "status": env.status,
            "statusDateTime": self._fmt(now),
            "uri": f"/envelopes/{envelope_id}",
        }

    @tool
    def get_envelope(self, envelope_id: Optional[str] = None, include: Optional[str] = None) -> dict:
        """Return the full Envelope for an existing envelope_id.

        Args:
            envelope_id: Envelope GUID to fetch.
            include: Comma-separated list of subresources to embed (custom_fields, documents, recipients, tabs).

        Returns:
            The Envelope object, or an ErrorDetails body when the envelope is unknown.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        include_set = set()
        if include:
            include_set = {x.strip() for x in include.split(",")}
        eid = env.envelope_id
        d = {
            "allowMarkup": env.allow_markup,
            "allowReassign": env.allow_reassign,
            "autoNavigation": env.auto_navigation,
            "brandId": env.brand_id,
            "certificateUri": f"/envelopes/{eid}/documents/certificate",
            "createdDateTime": env.created_datetime,
            "customFieldsUri": f"/envelopes/{eid}/custom_fields",
            "declinedDateTime": env.declined_datetime,
            "deliveredDateTime": env.delivered_datetime,
            "completedDateTime": env.completed_datetime,
            "documentsCombinedUri": f"/envelopes/{eid}/documents/combined",
            "documentsUri": f"/envelopes/{eid}/documents",
            "emailBlurb": env.email_blurb,
            "emailSubject": env.email_subject,
            "enableWetSign": env.enable_wet_sign,
            "enforceSignerVisibility": env.enforce_signer_visibility,
            "envelopeId": eid,
            "envelopeIdStamping": env.envelope_id_stamping,
            "envelopeUri": env.envelope_uri,
            "expireAfter": env.expire_after,
            "expireDatetime": env.expire_datetime,
            "expireEnabled": env.expire_enabled,
            "initialSentDateTime": env.initial_sent_datetime,
            "is21CFRPart11": env.is21_cfr_part11,
            "isSignatureProviderEnvelope": env.is_signature_provider_envelope,
            "lastModifiedDateTime": env.last_modified_datetime,
            "messageLock": env.message_lock,
            "notificationUri": f"/envelopes/{eid}/notification",
            "purgeState": env.purge_state,
            "recipientsLock": env.recipients_lock,
            "recipientsUri": f"/envelopes/{eid}/recipients",
            "sender": dict(env.sender),
            "sentDateTime": env.sent_datetime,
            "signingLocation": env.signing_location,
            "status": env.status,
            "statusChangedDateTime": env.status_changed_datetime,
            "templatesUri": f"/envelopes/{eid}/templates",
            "transactionId": env.transaction_id,
            "voidedDateTime": env.voided_datetime,
            "voidedReason": env.voided_reason,
        }
        if "custom_fields" in include_set:
            d["customFields"] = self._custom_fields_to_output(env.custom_fields)
        if "documents" in include_set:
            d["documents"] = [self._document_to_output(env, doc) for doc in env.documents]
        if "recipients" in include_set or "tabs" in include_set:
            d["recipients"] = self._recipients_to_output(env, "true" if "tabs" in include_set else "false")
        if "notification" in include_set:
            d["notification"] = self._notification_output(env.notification)
        return d

    @tool
    def list_status_changes(self, from_date: Optional[str] = None, to_date: Optional[str] = None,
                            status: Optional[str] = None, from_to_status: Optional[str] = "Changed",
                            envelope_ids: Optional[str] = None, transaction_ids: Optional[str] = None,
                            count: Optional[int] = None, start_position: Optional[int] = None,
                            custom_field: Optional[str] = None, email: Optional[str] = None,
                            user_name: Optional[str] = None) -> dict:
        """List envelopes whose status changed on or after from_date.

        Args:
            from_date: Earliest status-change date (required unless envelope_ids/transaction_ids given).
            to_date: Latest status-change date.
            status: Comma-separated envelope statuses to include.
            from_to_status: Filter on the status transition.
            envelope_ids: Comma-separated envelope GUIDs.
            transaction_ids: Comma-separated transaction ids.
            count: Maximum number of results.
            start_position: Zero-based start position.
            custom_field: name=value custom field filter.
            email: Filter by sender or recipient email.
            user_name: Filter by user name.

        Returns:
            EnvelopesInformation with pagination fields.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        if not from_date and not envelope_ids and not transaction_ids:
            return self._error("INVALID_REQUEST_BODY", "The fromDate field is required when no envelopeIds are provided.")
        empty = {"envelopes": [], "nextUri": "", "previousUri": "", "resultSetSize": "0",
                 "startPosition": "0", "endPosition": "0", "totalSetSize": "0"}
        if status and from_to_status and from_to_status.lower() != "changed":
            status_set = {s.strip().lower() for s in status.split(",")}
            if from_to_status.lower() not in status_set:
                return empty
        envs = list(self.config.envelopes.values())
        if envelope_ids:
            ids = [x.strip() for x in envelope_ids.split(",")]
            envs = [e for e in envs if e.envelope_id in ids]
        if transaction_ids:
            tids = [x.strip() for x in transaction_ids.split(",")]
            envs = [e for e in envs if e.transaction_id in tids]
        if from_date:
            fd = self._parse(from_date)
            envs = [e for e in envs if e.status_changed_datetime and self._parse(e.status_changed_datetime) >= fd]
        if to_date:
            td = self._parse(to_date)
            envs = [e for e in envs if e.status_changed_datetime and self._parse(e.status_changed_datetime) <= td]
        if status:
            status_set = {s.strip().lower() for s in status.split(",")}
            envs = [e for e in envs if e.status.lower() in status_set]
        if custom_field:
            name, _, value = custom_field.partition("=")
            def _match_cf(e):
                for cf in e.custom_fields.text_custom_fields + e.custom_fields.list_custom_fields:
                    if cf.name == name and cf.value == value:
                        return True
                return False
            envs = [e for e in envs if _match_cf(e)]
        if email:
            envs = [e for e in envs if e.sender.get("email") == email
                    or any(r.email == email for r in self._all_recipients(e))]
        if user_name:
            envs = [e for e in envs if e.sender.get("user_name") == user_name
                    or any(r.name == user_name for r in self._all_recipients(e))]
        envs.sort(key=lambda e: (e.status_changed_datetime, e.envelope_id))
        total = len(envs)
        start = start_position or 0
        if count is not None:
            envs = envs[start:start + count]
        else:
            envs = envs[start:]
        return {
            "envelopes": [self._envelope_summary_for_list(e) for e in envs],
            "nextUri": "",
            "previousUri": "",
            "resultSetSize": str(len(envs)),
            "startPosition": str(start),
            "endPosition": str(start + len(envs) - 1 if envs else 0),
            "totalSetSize": str(total),
        }

    @tool
    def update_envelope(self, envelope_id: Optional[str] = None, advanced_update: Optional[str] = None,
                        resend_envelope: Optional[str] = None, status: Optional[str] = None,
                        voided_reason: Optional[str] = None, email_subject: Optional[str] = None,
                        email_blurb: Optional[str] = None, purge_state: Optional[str] = None,
                        recipients: Optional[dict] = None, custom_fields: Optional[dict] = None,
                        notification: Optional[dict] = None) -> dict:
        """Update an existing envelope: send, void, correct, purge, or resend.

        Args:
            envelope_id: Envelope GUID to update.
            advanced_update: true/false; correct an in-process envelope.
            resend_envelope: true/false; re-send to recipients who have not completed.
            status: New status: sent or voided.
            voided_reason: Reason required when voiding.
            email_subject: New email subject for a draft.
            email_blurb: New email blurb for a draft.
            purge_state: documents_queued or documents_and_metadata_queued (completed only).
            recipients: Replacement recipients (correction path).
            custom_fields: Custom field updates.
            notification: Notification updates.

        Returns:
            EnvelopeUpdateSummary on success, or an ErrorDetails body.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        if env.status in {"declined", "voided"}:
            return self._error("ENVELOPE_CANNOT_BE_MODIFIED", "Terminal envelopes cannot be modified.")
        if env.status == "completed":
            if purge_state in {"documents_queued", "documents_and_metadata_queued"}:
                if any(d.authoritative_copy for d in env.documents):
                    return self._error("PURGE_NOT_ALLOWED", "Authoritative-copy documents cannot be purged.")
                env.purge_state = purge_state
                env.last_modified_datetime = self._fmt(self._now())
                return self._envelope_update_summary(env)
            return self._error("ENVELOPE_CANNOT_BE_MODIFIED", "Completed envelopes cannot be modified.")
        if purge_state is not None:
            return self._error("INVALID_PURGE_STATE", "Only completed envelopes can be purged.")
        if status == "voided":
            if not voided_reason:
                return self._error("VOIDED_REASON_REQUIRED", "A voidedReason is required when voiding an envelope.")
            env.status = "voided"
            env.voided_datetime = self._fmt(self._now())
            env.voided_reason = voided_reason
            env.status_changed_datetime = self._fmt(self._now())
            self._fire([], "Voided", env.envelope_id, "", env.voided_datetime)
            self._add_audit(env, "Voided", env.voided_datetime, "Contracts Operations")
            return self._envelope_update_summary(env)
        if status == "sent" and env.status == "created":
            self._send_draft(env)
            return self._envelope_update_summary(env)
        if email_subject is not None:
            env.email_subject = email_subject
        if email_blurb is not None:
            env.email_blurb = email_blurb
        if notification is not None:
            self._apply_notification(env, notification)
        if custom_fields is not None:
            env.custom_fields = self._parse_custom_fields(custom_fields)
        if recipients is not None:
            new_recipients = self._parse_recipients(recipients)
            is_correction = env.status in {"sent", "delivered", "signed", "correct"}
            self._apply_recipients_update(env, new_recipients, resend_envelope == "true", is_correction)
            results = [{"recipientId": r.recipient_id, "errorDetails": None, "recipientStatus": r.status}
                       for r in self._all_recipients(env)]
            return self._envelope_update_summary(env, recipient_results=results)
        if resend_envelope == "true":
            self._resend(env)
        env.last_modified_datetime = self._fmt(self._now())
        self._evaluate()
        return self._envelope_update_summary(env)

    @tool
    def update_notification(self, envelope_id: Optional[str] = None,
                            envelope_notification_request: Optional[dict] = None) -> dict:
        """Set or read the envelope's reminder and expiration settings.

        Args:
            envelope_id: Envelope GUID.
            envelope_notification_request: Object with use_account_defaults, reminders, and expirations.

        Returns:
            The effective Notification object.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        if env.status in {"completed", "declined", "voided"}:
            return self._error("ENVELOPE_CANNOT_BE_MODIFIED", "Terminal envelopes cannot be modified.")
        self._apply_notification(env, envelope_notification_request)
        return self._notification_output(env.notification)

    @tool
    def get_recipients(self, envelope_id: Optional[str] = None, include_tabs: Optional[str] = None) -> dict:
        """Return recipient collections grouped by type.

        Args:
            envelope_id: Envelope GUID.
            include_tabs: true/false; embed each recipient's tabs.

        Returns:
            EnvelopeRecipients with per-recipient status, timestamps, and tabs.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        return self._recipients_to_output(env, include_tabs or "false")

    @tool
    def update_recipients(self, envelope_id: Optional[str] = None, recipients: Optional[dict] = None,
                          resend_envelope: Optional[str] = None) -> dict:
        """Replace recipients on a draft or correct a sent envelope.

        Args:
            envelope_id: Envelope GUID.
            recipients: Full Recipients object replacing the current recipients.
            resend_envelope: true/false; re-send to outstanding recipients after save.

        Returns:
            EnvelopeUpdateSummary with recipient_update_results.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        if env.status in {"completed", "declined", "voided"}:
            return self._error("ENVELOPE_CANNOT_BE_MODIFIED", "Terminal envelopes cannot be modified.")
        if recipients is None:
            return self._error("INVALID_REQUEST_BODY", "recipients is required.")
        new_recipients = self._parse_recipients(recipients)
        is_correction = env.status in {"sent", "delivered", "signed", "correct"}
        self._apply_recipients_update(env, new_recipients, resend_envelope == "true", is_correction)
        results = [{"recipientId": r.recipient_id, "errorDetails": None, "recipientStatus": r.status}
                   for r in self._all_recipients(env)]
        self._evaluate()
        return self._envelope_update_summary(env, recipient_results=results)

    @tool
    def get_recipient_tabs(self, envelope_id: Optional[str] = None, recipient_id: Optional[str] = None) -> dict:
        """Return a recipient's tabs grouped by tab type.

        Args:
            envelope_id: Envelope GUID.
            recipient_id: Recipient owning the tabs.

        Returns:
            EnvelopeRecipientTabs; tabs whose anchor was not found carry error_details.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        r = self._find_recipient(env, recipient_id)
        if r is None:
            return self._error("RECIPIENT_DOES_NOT_EXIST", "The specified recipient does not exist.")
        return self._tabs_to_output(r.tabs)

    @tool
    def update_recipient_tabs(self, envelope_id: Optional[str] = None, recipient_id: Optional[str] = None,
                              tabs: Optional[dict] = None, resend_envelope: Optional[str] = None) -> dict:
        """Add, remove, or reposition tabs for a recipient.

        Args:
            envelope_id: Envelope GUID.
            recipient_id: Recipient owning the tabs.
            tabs: EnvelopeRecipientTabs object with tab arrays by tab type.
            resend_envelope: true/false; re-send to outstanding recipients after save.

        Returns:
            EnvelopeUpdateSummary with tab_update_results.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        if env.status in {"completed", "declined", "voided"}:
            return self._error("ENVELOPE_CANNOT_BE_MODIFIED", "Terminal envelopes cannot be modified.")
        r = self._find_recipient(env, recipient_id)
        if r is None:
            return self._error("RECIPIENT_DOES_NOT_EXIST", "The specified recipient does not exist.")
        if tabs is None:
            return self._error("INVALID_REQUEST_BODY", "tabs is required.")
        now = self._now()
        is_correction = env.status in {"sent", "delivered", "signed", "correct"}
        if is_correction:
            env.status = "correct"
            env.status_changed_datetime = self._fmt(now)
            self.config.correction_count += 1
        r.tabs = self._parse_tabs(tabs, r.recipient_id, "1")
        self._place_all_tabs(env)
        if is_correction:
            env.status = "sent"
            env.status_changed_datetime = self._fmt(now)
            env.recipient_views = {}
            self._add_audit(env, "Corrected", self._fmt(now), "Contracts Operations")
            self._resend(env)
        env.last_modified_datetime = self._fmt(now)
        tab_results = {}
        for key, coll in r.tabs.items():
            tab_results[_camel(key)] = [
                {"tabId": t.tab_id, "tabLabel": t.tab_label,
                 "status": "added" if t.tab_id else "error"}
                for t in coll]
        self._evaluate()
        return self._envelope_update_summary(env, tab_results=tab_results)

    @tool
    def list_documents(self, envelope_id: Optional[str] = None) -> dict:
        """Return metadata for the documents in an envelope.

        Args:
            envelope_id: Envelope GUID.

        Returns:
            A documents array with documentId, name, type, uri, order, pages, size.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        return {"documents": [self._document_to_output(env, d) for d in env.documents]}

    @tool
    def get_document(self, envelope_id: Optional[str] = None, document_id: Optional[str] = None) -> dict:
        """Return the content of one document in the envelope.

        Args:
            envelope_id: Envelope GUID.
            document_id: Document id.

        Returns:
            The document content as base64.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        doc = self._find_doc(env, document_id)
        if doc is None:
            return self._error("DOCUMENT_DOES_NOT_EXIST", "The specified document does not exist.")
        return {"document_base64": "JVBERi0xLjQK...", "content_type": "application/pdf"}

    @tool
    def get_combined_document(self, envelope_id: Optional[str] = None) -> dict:
        """Return all documents of the envelope combined into one PDF.

        Args:
            envelope_id: Envelope GUID.

        Returns:
            The combined document content as base64.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        return {"document_base64": "JVBERi0xLjQK...", "content_type": "application/pdf"}

    @tool
    def get_certificate(self, envelope_id: Optional[str] = None) -> dict:
        """Return the Certificate of Completion for a completed envelope.

        Args:
            envelope_id: Completed envelope GUID.

        Returns:
            The certificate content as base64, or an ErrorDetails body before completion.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        if env.status != "completed":
            return self._error("NOT_COMPLETED", "The certificate is available only after the envelope is completed.")
        return {"document_base64": "JVBERi0xLjQK...", "content_type": "application/pdf"}

    @tool
    def get_custom_fields(self, envelope_id: Optional[str] = None) -> dict:
        """Return the envelope's text and list custom fields.

        Args:
            envelope_id: Envelope GUID.

        Returns:
            CustomFields with textCustomFields and listCustomFields arrays.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        return self._custom_fields_to_output(env.custom_fields)

    @tool
    def get_audit_events(self, envelope_id: Optional[str] = None) -> dict:
        """Return chronological audit events for an envelope.

        Args:
            envelope_id: Envelope GUID.

        Returns:
            An auditEvents array of event_fields name/value pairs.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        return {"auditEvents": [
            {"eventFields": [{"name": f.name, "value": f.value, "originalValue": f.original_value}
                             for f in ev.event_fields]}
            for ev in env.audit_events]}

    @tool
    def create_recipient_view(self, envelope_id: Optional[str] = None,
                              authentication_method: Optional[str] = "none",
                              client_user_id: Optional[str] = None, email: Optional[str] = None,
                              user_name: Optional[str] = None, return_url: Optional[str] = None,
                              recipient_id: Optional[str] = None, user_id: Optional[str] = None) -> dict:
        """Create an embedded signing URL and run the recipient's ceremony.

        Args:
            envelope_id: Envelope GUID.
            authentication_method: none, email, etc.
            client_user_id: Client user id from the recipient's create-time definition.
            email: Recipient email from the create-time definition.
            user_name: Recipient name from the create-time definition.
            return_url: URL to return to after signing.
            recipient_id: Recipient id in the envelope.
            user_id: Optional user GUID.

        Returns:
            The signing URL, or an ErrorDetails body on mismatch/unavailability.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        env = self.config.envelopes.get(envelope_id)
        if env is None:
            return self._error("ENVELOPE_DOES_NOT_EXIST", "The specified envelope does not exist.")
        r = self._find_recipient(env, recipient_id)
        if r is None:
            return self._error("RECIPIENT_DOES_NOT_EXIST", "The specified recipient does not exist.")
        if (user_name or "") != (r.name or "") or (email or "") != (r.email or "") or \
           (client_user_id or "") != (r.client_user_id or ""):
            return self._error("RECIPIENT_MISMATCH",
                               "The recipient name, email, or clientUserId does not match the envelope recipient.")
        if r.recipient_type != "signer":
            return self._error("RECIPIENT_NOT_AVAILABLE", "Recipient views can only be created for signers.")
        if r.status not in {"sent", "delivered"}:
            return self._error("RECIPIENT_NOT_AVAILABLE", "The recipient is not currently available for signing.")
        now = self._now()
        url = "https://demo.docusign.net/Signing/" + self._guid(
            "view:" + env.envelope_id + ":" + r.recipient_id).replace("-", "") + "?ti=1"
        env.recipient_views[r.recipient_id] = {
            "url": url,
            "expires_at": self._fmt(now + timedelta(minutes=5)),
            "used": "false",
        }
        # Run the ceremony immediately (the URL is opened as part of this call).
        persona = self._persona(r)
        r.delivered_datetime = self._fmt(now)
        if persona == "priya" and self._id_check_fails(r):
            r.status = "authenticationFailed"
            r.recipient_authentication_status = RecipientAuthenticationStatus(
                id_lookup_result=IdLookupResult(
                    status="failed",
                    failure_description="ID Check did not pass. Expected SSN4 ending 8891.",
                ))
            self._fire([], "AuthenticationFailed", env.envelope_id, r.recipient_id, r.delivered_datetime)
            self._add_audit(env, "AuthenticationFailed", r.delivered_datetime, r.name)
            env.recipient_views[r.recipient_id]["used"] = "true"
        else:
            r.status = "delivered"
            self._fire([], "Delivered", env.envelope_id, r.recipient_id, r.delivered_datetime)
            self._add_audit(env, "Viewed", r.delivered_datetime, r.name)
            if r.recipient_type == "signer" and self._signer_can_complete(r):
                r.status = "signed"
                r.signed_datetime = self._fmt(now)
                self._fill_tabs(r, now)
                self._add_audit(env, "Signed", r.signed_datetime, r.name)
            env.recipient_views[r.recipient_id]["used"] = "true"
        self._process_recipients(env, now, now, [])
        self._recompute_status(env, now, [])
        self._evaluate()
        return {"url": url}

    @tool
    def create_template(self, envelope_template: Optional[dict] = None) -> dict:
        """Create a reusable template.

        Args:
            envelope_template: EnvelopeTemplate object describing the template.

        Returns:
            TemplateSummary with templateId and name.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        if not envelope_template:
            return self._error("INVALID_REQUEST_BODY", "envelope_template is required.")
        d = _snake_dict_keys(envelope_template)
        name = d.get("name", "")
        tpl_id = "tpl_" + self._guid("template:" + name + ":" + str(len(self.config.templates) + 1)).replace("-", "")[:8]
        recipients = []
        for item in d.get("recipients", []) or []:
            r = self._parse_recipient(item)
            r.recipient_type = _snake_dict_keys(item).get("type", "signer")
            recipients.append(r)
        tpl = Template(
            template_id=tpl_id,
            name=name,
            description=d.get("description", ""),
            shared=d.get("shared", "false"),
            folder_id=d.get("folder_id", ""),
            documents=[self._parse_document(x) for x in (d.get("documents", []) or [])],
            recipients=recipients,
            created=self._fmt(self._now()),
            last_modified=self._fmt(self._now()),
        )
        self.config.templates[tpl_id] = tpl
        return {"templateId": tpl_id, "name": name}

    @tool
    def get_template(self, template_id: Optional[str] = None) -> dict:
        """Return one template including documents, roles, and pre-placed tabs.

        Args:
            template_id: Template GUID.

        Returns:
            EnvelopeTemplate with recipients and documents.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        tpl = self.config.templates.get(template_id)
        if tpl is None:
            return self._error("TEMPLATE_NOT_FOUND", f"The template '{template_id}' does not exist.")
        return {
            "templateId": tpl.template_id,
            "name": tpl.name,
            "description": tpl.description,
            "shared": tpl.shared,
            "folderId": tpl.folder_id,
            "documents": [{"documentId": d.document_id, "name": d.name, "fileExtension": d.file_extension}
                          for d in tpl.documents],
            "recipients": [
                {"roleName": r.role_name, "name": r.name, "email": r.email,
                 "routingOrder": r.routing_order, "recipientType": r.recipient_type,
                 "tabs": self._tabs_to_output(r.tabs)}
                for r in tpl.recipients],
            "created": tpl.created,
            "lastModified": tpl.last_modified,
        }

    @tool
    def list_templates(self, include: Optional[str] = None, count: Optional[int] = None,
                       start_position: Optional[int] = None) -> dict:
        """List templates.

        Args:
            include: Comma-separated subresources to include.
            count: Maximum results.
            start_position: Zero-based start position.

        Returns:
            envelopeTemplates array with pagination fields.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        templates = sorted(self.config.templates.values(), key=lambda t: (t.name, t.template_id))
        total = len(templates)
        start = start_position or 0
        if count is not None:
            templates = templates[start:start + count]
        else:
            templates = templates[start:]
        return {
            "envelopeTemplates": [{"templateId": t.template_id, "name": t.name, "description": t.description}
                                  for t in templates],
            "resultSetSize": str(len(templates)),
            "totalSetSize": str(total),
        }

    @tool
    def advance_time(self, hours: Optional[int] = None, days: Optional[int] = None) -> dict:
        """Advance the simulation clock and process pending recipient actions.

        Args:
            hours: Number of sim hours to advance, 1-168.
            days: Alias for hours; days * 24 hours.

        Returns:
            A list of Connect-style events that fired during the window.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        if hours is None and days is None:
            return self._error("INVALID_REQUEST_BODY", "Either hours or days must be provided.")
        if hours is None:
            hours = days * 24
        if not isinstance(hours, int) or not (1 <= hours <= 168):
            return self._error("INVALID_HOURS", "hours must be between 1 and 168.")
        old_dt = self._now()
        new_dt = old_dt + timedelta(hours=hours)
        self.config.current_datetime = self._fmt(new_dt)
        events = []
        for env in list(self.config.envelopes.values()):
            # Recipient-view URLs are valid for only 5 sim-minutes.
            expired = [rid for rid, v in env.recipient_views.items()
                       if v.get("expires_at") and self._parse(v["expires_at"]) < new_dt]
            for rid in expired:
                del env.recipient_views[rid]
            self._process_envelope(env, old_dt, new_dt, events)
        self._evaluate()
        return {"events": events}

    @tool
    def list_agreements(self, status: Optional[str] = None, effective_date: Optional[str] = None,
                        party: Optional[str] = None) -> dict:
        """List agreements in the post-signature repository.

        Args:
            status: Filter by agreement status, e.g. COMPLETE.
            effective_date: Filter by effective date.
            party: Filter by party name.

        Returns:
            An agreements array of AI-extracted agreement objects.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        agrs = list(self.config.agreements.values())
        if status:
            agrs = [a for a in agrs if a.status == status]
        if effective_date:
            agrs = [a for a in agrs if a.effective_date == effective_date]
        if party:
            agrs = [a for a in agrs if any(p.name == party for p in a.parties)]
        agrs.sort(key=lambda a: (a.effective_date, a.agreement_id))
        return {"agreements": [self._agreement_to_output(a) for a in agrs]}

    @tool
    def get_agreement(self, agreement_id: Optional[str] = None) -> dict:
        """Return a single agreement by agreement_id.

        Args:
            agreement_id: Agreement ID.

        Returns:
            The agreement object, or an ErrorDetails body when unknown.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        a = self.config.agreements.get(agreement_id)
        if a is None:
            return self._error("AGREEMENT_NOT_FOUND", "The specified agreement does not exist.")
        return self._agreement_to_output(a)

    @tool
    def delete_agreement(self, agreement_id: Optional[str] = None) -> dict:
        """GDPR/CCPA-compliant removal of an agreement.

        Args:
            agreement_id: Agreement ID to delete.

        Returns:
            A deletion confirmation.
        """
        if not self._bump():
            return self._error("CALL_LIMIT_REACHED", "The 150-call limit has been reached.")
        if agreement_id not in self.config.agreements:
            return self._error("AGREEMENT_NOT_FOUND", "The specified agreement does not exist.")
        del self.config.agreements[agreement_id]
        return {"status": "deleted", "agreementId": agreement_id}

    @tool
    def status(self) -> dict:
        """Return a full environment snapshot with no side effects.

        Returns:
            Phase, sim datetime, call count, envelopes, agreements, account defaults,
            correction count, and renewal deadline.
        """
        self._evaluate()
        envelopes = []
        for env in self.config.envelopes.values():
            envelopes.append({
                "envelope_id": env.envelope_id,
                "status": env.status,
                "template_id": env.template_id,
                "email_subject": env.email_subject,
                "recipients": [
                    {"recipient_id": r.recipient_id, "name": r.name, "email": r.email,
                     "status": r.status, "routing_order": r.routing_order}
                    for r in self._all_recipients(env)
                ],
            })
        return {
            "is_active": self.config.is_active,
            "phase": self.config.phase,
            "current_datetime": self.config.current_datetime,
            "total_calls": self.config.total_calls,
            "account_defaults": self.config.account_defaults.model_dump(),
            "correction_count": self.config.correction_count,
            "completed_envelopes": self.config.completed_envelopes,
            "renewal_deadline": self.config.renewal_deadline,
            "envelopes": envelopes,
            "agreements": [a.model_dump() for a in self.config.agreements.values()],
        }


TOOL_CLASS = SignatureFlow
