"""HazardousWasteManifestDesk.

An environmental-compliance desk for a single RCRA large-quantity-generator site
(EPA ID VATESTGEN001) that operates the chain-of-custody ledger for hazardous-waste
shipments through EPA's e-Manifest system: manifests are created, waste-lined, signed
in strict sequence by generator / transporters / TSDF, then rejected, residued,
discrepant, forwarded, corrected and biennially reported against statutory clocks.
"""

import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Shared value objects
# ---------------------------------------------------------------------------

class DomainModel(BaseModel):
    """Base model: assignment validation keeps corrections type-safe."""

    model_config = ConfigDict(validate_assignment=True)


class StateCode(DomainModel):
    """A two-letter state code with its name."""

    code: str = Field(default="", description="Two-letter state code")
    name: str = Field(default="", description="State name")


class Country(DomainModel):
    """A country code with its name."""

    code: str = Field(default="US", description="Two-letter country code")
    name: str = Field(default="United States", description="Country name")


class Address(DomainModel):
    """An RCRAInfo Address object."""

    address1: str = Field(default="", description="First address line, <=50 characters")
    address2: str = Field(default="", description="Second address line")
    city: str = Field(default="", description="City, <=25 characters")
    state: StateCode = Field(default_factory=StateCode, description="State code and name")
    country: Country = Field(default_factory=Country, description="Country code and name")
    zip: str = Field(default="", description="Postal code")


class Phone(DomainModel):
    """A phone number with an optional extension."""

    number: str = Field(default="", description="Phone number, ###-###-#### format")
    extension: str = Field(default="", description="Extension, <=6 characters")


class Contact(DomainModel):
    """A handler contact."""

    first_name: str = Field(default="", description="First name, <=38 characters")
    last_name: str = Field(default="", description="Last name, <=38 characters")
    phone: Phone = Field(default_factory=Phone, description="Contact phone")
    email: str = Field(default="", description="Contact email address")
    company_name: str = Field(default="", description="Company name, <=80 characters")


class Signer(DomainModel):
    """The e-Manifest user who produced a signature."""

    user_id: str = Field(default="", description="RCRAInfo user id")
    first_name: str = Field(default="", description="Signer first name")
    middle_initial: str = Field(default="", description="Signer middle initial")
    last_name: str = Field(default="", description="Signer last name")
    phone: str = Field(default="", description="Signer phone")
    email: str = Field(default="", description="Signer email")
    company_name: str = Field(default="", description="Signer company")
    contact_type: str = Field(default="Email", description="Email | Text | Voice")


class DocumentInfo(DomainModel):
    """Metadata for a document attached to a manifest."""

    name: str = Field(default="", description="Document file name")
    size: int = Field(default=0, ge=0, description="Document size in bytes")
    mime_type: str = Field(default="TEXT_HTML", description="APPLICATION_PDF | TEXT_HTML")


class CodeDescription(DomainModel):
    """A controlled code paired with its published description."""

    code: str = Field(default="", description="Controlled code value")
    description: str = Field(default="", description="Published description of the code")


class Comment(DomainModel):
    """A manifest or waste-line comment."""

    label: str = Field(default="", description="Comment label")
    description: str = Field(default="", description="Comment text")
    handler_id: str = Field(default="", description="EPA ID of the commenting handler")


# ---------------------------------------------------------------------------
# Site profile
# ---------------------------------------------------------------------------

class PolicyWindows(DomainModel):
    """Environment policy windows that drive every statutory clock."""

    discrepancy_window_days: int = Field(default=20, ge=0, description="Days to resolve or report a discrepancy (40 CFR 264.72)")
    delivery_followup_window_days: int = Field(default=45, ge=0, description="Days before the signed return copy triggers a delivery follow-up (40 CFR 262.42(a)(1))")
    exception_report_window_days: int = Field(default=60, ge=0, description="Days before the exception report is due (40 CFR 262.42(a)(2))")
    retention_years: int = Field(default=3, ge=0, description="Record-retention years after the TSDF signature (40 CFR 262.40)")
    state_correction_response_days: int = Field(default=30, ge=0, description="State-set days to answer a correction request")
    public_disclosure_days: int = Field(default=90, ge=0, description="Days after completion before the manifest is publicly visible")


class SiteProfile(DomainModel):
    """Read-only identity, capability and policy configuration of the operating site."""

    site_id: str = Field(default="VATESTGEN001", description="EPA site ID of the operating site")
    site_name: str = Field(default="Example LQG Site", description="Site name, <=80 characters")
    site_type: str = Field(default="Generator", description="Fixed role of this site: Generator")
    mailing_address: Address = Field(default_factory=Address, description="Mailing address")
    site_address: Address = Field(default_factory=Address, description="Physical location address")
    contact: Contact = Field(default_factory=Contact, description="Primary site contact")
    emergency_phone: Phone = Field(default_factory=Phone, description="Emergency phone, ###-###-#### format")
    generator_size_category: str = Field(default="LQG", description="LQG | SQG | VSQG per 40 CFR 262.13")
    epa_region: int = Field(default=3, ge=1, le=10, description="EPA region 1-10")
    authorized_state: str = Field(default="VA", description="Two-letter state code of the authorized program")
    can_esign: bool = Field(default=True, description="At least one site user can electronically sign")
    limited_esign: bool = Field(default=True, description="At least one preparer user can quick-sign")
    has_registered_emanifest_user: bool = Field(default=True, description="Site has a registered e-Manifest user")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Environment policy windows")
    today: str = Field(default="2026-02-17", description="Simulated current date; basis for every days_remaining")


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

class Handler(DomainModel):
    """An outside party to a manifest: generator, transporter, TSDF or broker."""

    site_id: str = Field(default="", description="EPA site ID (epaSiteId)")
    name: str = Field(default="", description="Handler name, <=80 characters")
    site_type: str = Field(default="Generator", description="Generator | Transporter | Tsdf | Broker")
    state_code: str = Field(default="", description="Two-character state code; half of the Site IDs lookup key")
    mailing_address: Address = Field(default_factory=Address, description="Mailing address")
    site_address: Address = Field(default_factory=Address, description="Physical location address")
    contact: Contact = Field(default_factory=Contact, description="Primary contact")
    registered: bool = Field(default=False, description="Registered in RCRAInfo")
    can_esign: bool = Field(default=False, description="May sign a manifest electronically")
    limited_esign: bool = Field(default=False, description="May quick-sign a manifest")
    has_registered_emanifest_user: bool = Field(default=False, description="Has a registered e-Manifest user")
    site_state: StateCode = Field(default_factory=StateCode, description="Handler state code and name")
    order: int = Field(default=0, ge=0, description="Transporter order 1..n when used as a manifest transporter")


# ---------------------------------------------------------------------------
# Waste lines
# ---------------------------------------------------------------------------

class DotInformation(DomainModel):
    """DOT shipping information for a waste line."""

    id_number: CodeDescription = Field(default_factory=CodeDescription, description="DOT id number, e.g. UN3432")
    printed_dot_information: str = Field(default="", description="Printed DOT shipping description, <=500 characters")


class Quantity(DomainModel):
    """Container and quantity data for a waste line."""

    container_number: int = Field(default=0, ge=0, le=99999, description="Number of containers, 0-99999")
    container_type: CodeDescription = Field(default_factory=CodeDescription, description="Container type code")
    quantity: float = Field(default=0.0, ge=0.0, le=99999999999.0, description="Quantity, 0-99999999999")
    unit_of_measurement: CodeDescription = Field(default_factory=CodeDescription, description="Quantity unit of measurement code")


class HazardousWaste(DomainModel):
    """EPA and state waste codes carried by a waste line."""

    federal_waste_codes: List[CodeDescription] = Field(default=[], description="Federal EPA waste codes, e.g. D001")
    tsdf_state_waste_codes: List[CodeDescription] = Field(default=[], description="TSDF state waste codes")
    generator_state_waste_codes: List[CodeDescription] = Field(default=[], description="Generator state waste codes")
    tx_waste_codes: List[str] = Field(default=[], description="Texas 8-character waste codes")


class BrInfo(DomainModel):
    """Biennial-report information for a waste line."""

    density: float = Field(default=0.0, ge=0.0, le=999.99, description="Density, <=999.99 with 2 decimals")
    density_unit_of_measurement: CodeDescription = Field(default_factory=CodeDescription, description="1 = lbs/gal, 2 = kg/l")
    form_code: CodeDescription = Field(default_factory=CodeDescription, description="EPA form code, e.g. W103")
    source_code: CodeDescription = Field(default_factory=CodeDescription, description="EPA source code, e.g. G05")
    waste_minimization_code: CodeDescription = Field(default_factory=CodeDescription, description="Waste minimization code")
    mixed_radioactive_waste: bool = Field(default=False, description="Mixed radioactive waste flag")


class PcbInfo(DomainModel):
    """PCB detail for a waste line."""

    load_type: CodeDescription = Field(default_factory=CodeDescription, description="PCB load type, e.g. BulkWaste")
    article_container_id: str = Field(default="", description="Article or container identifier")
    date_of_removal: str = Field(default="", description="Date of removal from service")
    weight: float = Field(default=0.0, ge=0.0, description="Weight in kilograms")
    waste_type: str = Field(default="", description="PCB waste type")
    bulk_identity: str = Field(default="", description="Bulk identity of the PCB waste")


class DiscrepancyResidueInfo(DomainModel):
    """Per-line discrepancy and residue flags."""

    waste_quantity: bool = Field(default=False, description="Quantity discrepancy flagged")
    waste_type: bool = Field(default=False, description="Waste-type discrepancy flagged")
    discrepancy_comments: str = Field(default="", description="Mandatory when a discrepancy flag is set, <=255 characters")
    residue: bool = Field(default=False, description="Container residue remains")
    residue_comments: str = Field(default="", description="Residue comments")


class WasteAdditionalInfo(DomainModel):
    """Additional information attached to a waste line."""

    consent_number: str = Field(default="", description="Import [0-9]{6}I[0-9]{5} or export [0-9]{6}E[0-9]{5} consent number")
    comments: List[Comment] = Field(default=[], description="Waste-line comments")
    handling_instructions: str = Field(default="", description="Handling instructions")
    pcb_alternate_designated_facility: str = Field(default="", description="Alternate designated facility for PCB waste")


class WasteLine(DomainModel):
    """One waste stream on a manifest."""

    line_number: int = Field(default=1, ge=1, description="Line number starting at 1; unique per manifest")
    dot_hazardous: bool = Field(default=False, description="Required; when true dot_information is required")
    epa_waste: bool = Field(default=False, description="Required; whether the line carries EPA waste codes")
    br: bool = Field(default=False, description="Required; whether biennial-report information is present")
    pcb: bool = Field(default=False, description="Required; when true pcb_infos is expected")
    waste_description: str = Field(default="", description="Waste description, required when dot_hazardous is false, <=500 characters")
    dot_information: Optional[DotInformation] = Field(default=None, description="DOT shipping information, required when dot_hazardous")
    quantity: Optional[Quantity] = Field(default=None, description="Container and quantity data")
    hazardous_waste: HazardousWaste = Field(default_factory=HazardousWaste, description="EPA and state waste codes")
    management_method: Optional[CodeDescription] = Field(default=None, description="Management method code, e.g. H010")
    br_info: Optional[BrInfo] = Field(default=None, description="Biennial-report information, required when br is true")
    pcb_infos: List[PcbInfo] = Field(default=[], description="PCB detail rows")
    discrepancy_residue_info: Optional[DiscrepancyResidueInfo] = Field(default=None, description="Discrepancy and residue flags")
    additional_info: Optional[WasteAdditionalInfo] = Field(default=None, description="Waste-line additional information")


# ---------------------------------------------------------------------------
# Manifest sub-objects
# ---------------------------------------------------------------------------

class PaperSignature(DomainModel):
    """A paper signature line."""

    printed_signature_name: str = Field(default="", description="Name printed on the signature line")
    printed_signature_date: str = Field(default="", description="Date printed on the signature line")


class RejectionInfo(DomainModel):
    """The receiving facility's rejection record."""

    transporter_on_site: bool = Field(default=False, description="Transporter was still on site at rejection")
    rejection_type: str = Field(default="", description="FullReject | PartialReject")
    alternate_designated_facility_type: str = Field(default="", description="Generator | Tsdf")
    alternate_designated_facility: Optional[Handler] = Field(default=None, description="Alternate receiving facility")
    generator_paper_signature: Optional[PaperSignature] = Field(default=None, description="Generator paper signature authorising the return")
    generator_electronic_signature: Optional[Signer] = Field(default=None, description="Generator electronic signature authorising the return")
    new_manifest_tracking_numbers: List[str] = Field(default=[], description="MTNs created to move the rejected waste")
    rejection_comments: str = Field(default="", description="Rejection explanation, 1-255 characters")
    rejected_line_numbers: List[int] = Field(default=[], description="Rejected waste lines on a partial reject")


class ImportGenerator(DomainModel):
    """The foreign generator of an imported shipment."""

    name: str = Field(default="", description="Foreign generator name")
    foreign_id: str = Field(default="", description="Foreign generator identifier")
    address: Address = Field(default_factory=Address, description="Foreign generator address")


class PortOfEntry(DomainModel):
    """A port of entry or exit."""

    state: StateCode = Field(default_factory=StateCode, description="Port state")
    city_port: str = Field(default="", description="City or port name")


class ImportInfo(DomainModel):
    """Import detail for a shipment."""

    import_generator: Optional[ImportGenerator] = Field(default=None, description="Foreign generator detail")
    port_of_entry: Optional[PortOfEntry] = Field(default=None, description="Port of entry detail")


class ExportInfo(DomainModel):
    """Export detail for a shipment."""

    exporter: Optional[Handler] = Field(default=None, description="Exporter handler")
    export_tsdf: Optional[Handler] = Field(default=None, description="Foreign receiving facility")
    final_transporter_paper_signature: Optional[PaperSignature] = Field(default=None, description="Final transporter paper signature")
    port_of_exit: Optional[PortOfEntry] = Field(default=None, description="Port of exit detail")


class AdditionalInfo(DomainModel):
    """Manifest-level additional information."""

    original_manifest_tracking_numbers: List[str] = Field(default=[], description="MTNs this manifest derives from")
    new_manifest_destination: str = Field(default="", description="OriginalGenerator | Tsdf")
    comments: List[Comment] = Field(default=[], description="Manifest comments")
    handling_instructions: str = Field(default="", description="Special handling instructions, <=4000 characters")


class CorrectionInfo(DomainModel):
    """Manifest correction chain state."""

    version_number: int = Field(default=0, ge=0, description="Assigned version number, 0 while under correction")
    active: bool = Field(default=False, description="Whether a correction is active")
    ppc_active: bool = Field(default=False, description="Whether the PPC correction workflow is active")
    epa_site_id: str = Field(default="", description="Site of the user driving the correction")
    initiator_role: str = Field(default="", description="Role that raised the correction")
    update_role: str = Field(default="", description="Role responsible for the correction")


class MtnValidationInfo(DomainModel):
    """Result of validating the MTN extracted from an uploaded form."""

    mtn_extraction_status: str = Field(default="NotStarted", description="NotStarted | Completed | Failed")
    mtns_match: bool = Field(default=False, description="Whether the PDF MTN matches the electronic MTN")
    pdf_mtn: str = Field(default="", description="MTN extracted from the uploaded PDF")
    pdf_mtn_unique: bool = Field(default=False, description="Whether the extracted MTN is unique")
    mtn_correct: bool = Field(default=False, description="Whether the extracted MTN is correct")
    mtn_rerun_counter: int = Field(default=0, ge=0, description="Number of MTN validation reruns")
    mtn_discrepancy_correction: bool = Field(default=False, description="Whether an MTN discrepancy correction was applied")


class Manifest(DomainModel):
    """The manifest aggregate: one uniform hazardous waste manifest."""

    manifest_tracking_number: str = Field(default="", description="MTN matching [0-9]{9}[A-Z]{3}")
    status: str = Field(default="Pending", description="NotAssigned | Pending | Scheduled | InTransit | ReadyForSignature | Signed | SignedComplete | Corrected | UnderCorrection | MtnValidationFailed")
    submission_type: str = Field(default="FullElectronic", description="FullElectronic | DataImage5Copy | Hybrid | Image")
    origin_type: str = Field(default="Service", description="Web | Service | Mail; Mail manifests cannot be saved")
    is_public: bool = Field(default=False, description="Publicly visible 90 days after completion")
    signature_status: bool = Field(default=False, description="True once the TSDF has certified the manifest")
    generator: Optional[Handler] = Field(default=None, description="Generator party")
    designated_facility: Optional[Handler] = Field(default=None, description="Receiving TSDF")
    broker: Optional[Handler] = Field(default=None, description="Optional broker")
    transporters: List[Handler] = Field(default=[], description="Ordered transporters, each carrying order 1..n")
    wastes: List[WasteLine] = Field(default=[], description="Waste lines")
    shipped_date: str = Field(default="", description="Date the waste was accepted by the initial transporter")
    received_date: str = Field(default="", description="Date the TSDF received the waste")
    certified_date: str = Field(default="", description="Date of the TSDF certification")
    certified_by: Optional[Signer] = Field(default=None, description="Signer who certified the manifest at the TSDF")
    rejection: bool = Field(default=False, description="True when the load was rejected")
    residue: bool = Field(default=False, description="True when container residues remain")
    rejection_info: Optional[RejectionInfo] = Field(default=None, description="Rejection block")
    discrepancy: bool = Field(default=False, description="True when any waste line carries a discrepancy flag")
    residue_new_manifest_tracking_numbers: List[str] = Field(default=[], description="MTNs created to ship residues onward")
    contains_previous_reject_or_residue: bool = Field(default=False, description="True when the manifest ships rejected waste or residue")
    is_import: bool = Field(default=False, description="Whether the shipment is an import")
    is_export: bool = Field(default=False, description="Whether the shipment is an export")
    import_info: Optional[ImportInfo] = Field(default=None, description="Import detail")
    export_info: Optional[ExportInfo] = Field(default=None, description="Export detail")
    correction_requests: List[str] = Field(default=[], description="Ids of CorrectionRequest records raised against this manifest")
    correction_info: CorrectionInfo = Field(default_factory=CorrectionInfo, description="Correction chain state")
    ppc_status: str = Field(default="Draft", description="PPC workflow status of the record")
    mtn_validation_info: MtnValidationInfo = Field(default_factory=MtnValidationInfo, description="MTN validation result")
    printed_document: Optional[DocumentInfo] = Field(default=None, description="Scanned form metadata")
    form_document: Optional[DocumentInfo] = Field(default=None, description="Rendered form metadata")
    additional_info: AdditionalInfo = Field(default_factory=AdditionalInfo, description="Additional information block")
    locked: bool = Field(default=False, description="True while the manifest sits in the signing queue")
    lock_reason: str = Field(default="", description="AsyncSign | EpaChangeBiller | EpaCorrection")
    created_date: str = Field(default="", description="Creation timestamp")
    updated_date: str = Field(default="", description="Last-update timestamp")


class Signature(DomainModel):
    """One party's chain-of-custody signature on one manifest."""

    signature_id: str = Field(default="", description="Environment identifier, e.g. SIG-0007")
    manifest_tracking_number: str = Field(default="", description="Owning manifest MTN")
    site_id: str = Field(default="", description="Signing handler EPA site ID")
    site_type: str = Field(default="Generator", description="Generator | Transporter | Tsdf | RejectionInfo_AlternateTsdf")
    transporter_order: int = Field(default=0, ge=0, description="Required only when site_type is Transporter")
    printed_signature_name: str = Field(default="", description="Required; truncated to 80 characters with a warning")
    printed_signature_date: str = Field(default="", description="Required; normalised to noon UTC with a warning")
    electronic_signature_date: str = Field(default="", description="System-captured timestamp")
    signature_type: str = Field(default="QuickerSign", description="NotSigned | TypedName | QuickSign | CROMERRSign | QuickerSign")
    signature_method: str = Field(default="QuickerSign", description="QuickerSign | QuickSign")
    signer: Signer = Field(default_factory=Signer, description="Signer identity")
    signer_role: str = Field(default="Industry", description="Industry | State | PPC | EPA")
    on_behalf: bool = Field(default=False, description="Signature given on behalf of the user")
    cromerr_activity_id: str = Field(default="", description="CROMERR audit activity identifier")
    cromerr_document_id: str = Field(default="", description="CROMERR audit document identifier")
    human_readable_document: DocumentInfo = Field(default_factory=DocumentInfo, description="Copy of Record document metadata")


# ---------------------------------------------------------------------------
# Discrepancy and exception reports
# ---------------------------------------------------------------------------

class ReconciliationAttempt(DomainModel):
    """One attempt to reconcile a discrepancy before filing."""

    party: str = Field(default="", description="Generator | Transporter")
    contacted_date: str = Field(default="", description="Date the party was contacted")
    outcome: str = Field(default="", description="Result of the contact")


class DiscrepancyReport(DomainModel):
    """The receiving facility's 20-day discrepancy-report obligation."""

    report_id: str = Field(default="", description="Environment identifier, e.g. DR-0004")
    manifest_tracking_number: str = Field(default="", description="Manifest received")
    receiving_facility_id: str = Field(default="", description="Designated or alternate receiving facility")
    discrepancy_types: List[str] = Field(default=[], description="QUANTITY | WASTE_TYPE | REJECTED_WASTE")
    discovered_date: str = Field(default="", description="Date the discrepancy was found; basis of the 20-day clock")
    resolution_due_date: str = Field(default="", description="discovered_date + discrepancy_window_days")
    reconciliation_attempts: List[ReconciliationAttempt] = Field(default=[], description="Reconciliation attempts")
    resolved: bool = Field(default=False, description="True once reconciled with the generator or transporter")
    resolution_notes: str = Field(default="", description="Free-text resolution record")
    manifest_copy_attached: bool = Field(default=True, description="Whether a legible manifest copy is attached")
    days_late: int = Field(default=0, ge=0, description="Days the filing was late")
    submitted_date: str = Field(default="", description="Date the report was filed; empty until filed")
    status: str = Field(default="OPEN", description="OPEN | RESOLVED | REPORT_DUE | REPORTED | REPORT_OVERDUE")


class FollowupContact(DomainModel):
    """One 45-day delivery follow-up contact."""

    party: str = Field(default="", description="Transporter | DesignatedFacility")
    contacted_date: str = Field(default="", description="Date of contact")
    outcome: str = Field(default="", description="Result of the contact")


class ExceptionReport(DomainModel):
    """The generator's 45-day contact / 60-day exception-report obligation."""

    exception_report_id: str = Field(default="", description="Environment identifier, e.g. ER-0002")
    manifest_tracking_number: str = Field(default="", description="Manifest whose signed return copy never arrived")
    basis_date: str = Field(default="", description="Waste-acceptance date by the initial transporter")
    followup_due_date: str = Field(default="", description="basis_date + 45 calendar days")
    followup_contacts: List[FollowupContact] = Field(default=[], description="Recorded 45-day contacts")
    submission_due_date: str = Field(default="", description="basis_date + 60 calendar days")
    submitted_date: str = Field(default="", description="Date the report was filed")
    cover_letter: str = Field(default="", description="Signed explanation of the efforts taken")
    manifest_copy_attached: bool = Field(default=False, description="Whether a legible manifest copy is attached")
    override_reason: str = Field(default="", description="Reason permitting an early filing")
    days_late: int = Field(default=0, ge=0, description="Days the filing was late")
    status: str = Field(default="FOLLOWUP_DUE", description="FOLLOWUP_DUE | FOLLOWUP_OVERDUE | DUE | SUBMITTED | OVERDUE")


# ---------------------------------------------------------------------------
# Corrections
# ---------------------------------------------------------------------------

class CorrectionSection(DomainModel):
    """A manifest section disputed by a state agency."""

    section_number: int = Field(default=0, ge=0, description="Number of the disputed manifest section")
    comments: str = Field(default="", description="The state's comments on the disputed section")


class CorrectionRequest(DomainModel):
    """A state agency's request to correct named sections of a signed manifest."""

    correction_request_id: str = Field(default="", description="Environment identifier, e.g. CR-0003")
    manifest_tracking_number: str = Field(default="", description="Manifest under correction")
    initiator_state: StateCode = Field(default_factory=StateCode, description="State agency that raised the request")
    correction_request_status: str = Field(default="Sent", description="NotSent | Sent | IndustryResponded | Cancelled")
    correction_request_date: str = Field(default="", description="Date the request was raised; basis of the response clock")
    response_due_date: str = Field(default="", description="correction_request_date + state_correction_response_days")
    sections: List[CorrectionSection] = Field(default=[], description="Disputed manifest sections")
    active: bool = Field(default=True, description="Whether the request is still open")
    corrected_fields: Dict[str, str] = Field(default={}, description="Dotted manifest paths corrected in the response")
    response_comments: str = Field(default="", description="Industry response comments")
    responded_date: str = Field(default="", description="Date the industry responded")


class ElectronicSignature(DomainModel):
    """The signature that sealed a manifest version."""

    signer: Signer = Field(default_factory=Signer, description="Signer identity")
    signature_date: str = Field(default="", description="Date the version was signed")
    human_readable_document: DocumentInfo = Field(default_factory=DocumentInfo, description="Copy of Record document metadata")


class ManifestVersion(DomainModel):
    """One entry in a manifest's correction version chain."""

    version_id: str = Field(default="", description="Environment identifier, e.g. MV-0001")
    manifest_tracking_number: str = Field(default="", description="Manifest this version belongs to")
    version_number: int = Field(default=0, ge=0, description="Assigned number; 0 while under correction")
    version_status: str = Field(default="Signed", description="Signed | UnderCorrection | Corrected | UnderPpcDataEntry")
    active: bool = Field(default=False, description="Whether this is the active version")
    ppc_status: str = Field(default="", description="PPC status of this version")
    electronic_signature: Optional[ElectronicSignature] = Field(default=None, description="Signature that sealed the version")
    epa_site_id: str = Field(default="", description="Site of the user who signed the version")
    created_date: str = Field(default="", description="Version creation timestamp")
    updated_date: str = Field(default="", description="Version last-update timestamp")
    updated_by: str = Field(default="", description="User who last updated the version")


# ---------------------------------------------------------------------------
# Biennial report
# ---------------------------------------------------------------------------

class BiennialReportLine(DomainModel):
    """One EPA Form 8700-13 A/B row built from a br=true waste line."""

    manifest_tracking_number: str = Field(default="", description="Manifest the line belongs to")
    line_number: int = Field(default=0, ge=0, description="Waste line number")
    epa_waste_codes: List[str] = Field(default=[], description="Federal waste codes on the line")
    form_code: CodeDescription = Field(default_factory=CodeDescription, description="EPA form code")
    source_code: CodeDescription = Field(default_factory=CodeDescription, description="EPA source code")
    generation_quantity: float = Field(default=0.0, ge=0.0, description="Quantity generated")
    unit_of_measurement: CodeDescription = Field(default_factory=CodeDescription, description="Unit of measurement")
    density: float = Field(default=0.0, ge=0.0, description="Density")
    density_unit_of_measurement: CodeDescription = Field(default_factory=CodeDescription, description="Density unit of measurement")
    waste_minimization_code: CodeDescription = Field(default_factory=CodeDescription, description="Waste minimization code")
    management_method: CodeDescription = Field(default_factory=CodeDescription, description="Management method")


class BiennialReport(DomainModel):
    """The large-quantity generator's March 1 EPA Form 8700-13 A/B filing."""

    report_id: str = Field(default="", description="Environment identifier, e.g. BR-2025")
    reporting_year: int = Field(default=0, ge=0, description="Reporting cycle year")
    site_id: str = Field(default="", description="Site filing the report")
    form: str = Field(default="EPA Form 8700-13 A/B", description="Report form")
    due_date: str = Field(default="", description="March 1 of the year following the reporting year")
    waste_lines: List[BiennialReportLine] = Field(default=[], description="One row per br=true waste line")
    total_generated_quantity: float = Field(default=0.0, ge=0.0, description="Aggregated generation quantity")
    submitted_date: str = Field(default="", description="Date filed; empty until submitted")
    status: str = Field(default="DRAFT", description="DRAFT | SUBMITTED | DUE | OVERDUE")


# ---------------------------------------------------------------------------
# Reference data and derived deadlines
# ---------------------------------------------------------------------------

class ReferenceRow(DomainModel):
    """One row of a controlled reference table."""

    code: str = Field(default="", description="Controlled code value")
    description: str = Field(default="", description="Published description of the code")
    searchable: bool = Field(default=False, description="On manifest_statuses: legal search filter")
    terminal: bool = Field(default=False, description="On manifest_statuses: ends the manifest lifecycle")
    regulation: str = Field(default="", description="On deadline_rules: cited regulation")
    window_days: int = Field(default=0, ge=0, description="On deadline_rules: window in days")
    basis: str = Field(default="", description="On deadline_rules: the clock's basis date")
    detail: str = Field(default="", description="Additional detail for the row")


class Deadline(DomainModel):
    """A derived statutory clock row; never stored, always recomputed."""

    deadline_id: str = Field(default="", description="Environment identifier, e.g. DL-0007")
    category: str = Field(default="", description="DELIVERY_FOLLOWUP | EXCEPTION_REPORT | DISCREPANCY_REPORT | DISCREPANCY_RESOLUTION | CORRECTION_RESPONSE | BIENNIAL_REPORT | RECORD_RETENTION")
    entity_ref: str = Field(default="", description="MTN, report id or correction request id")
    manifest_tracking_number: str = Field(default="", description="Owning manifest MTN when the clock belongs to one")
    obligation: str = Field(default="", description="Human description of the required action")
    regulation: str = Field(default="", description="Cited regulation")
    basis_date: str = Field(default="", description="Date the clock started")
    due_date: str = Field(default="", description="basis_date plus the window")
    days_remaining: int = Field(default=0, description="due_date minus today; negative means overdue")
    status: str = Field(default="SCHEDULED", description="SCHEDULED | DUE_SOON | OVERDUE | MET")


# ---------------------------------------------------------------------------
# Seed fixtures
# ---------------------------------------------------------------------------

def _camel(name: str) -> str:
    """Convert a snake_case identifier to camelCase."""
    parts = name.split("_")
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])


def _snake(name: str) -> str:
    """Convert a camelCase identifier to snake_case."""
    out: List[str] = []
    for ch in str(name):
        if ch.isupper():
            out.append("_")
            out.append(ch.lower())
        else:
            out.append(ch)
    return "".join(out).lstrip("_")


def _camel_dict(value):
    """Recursively camelCase the keys of a dumped model."""
    if isinstance(value, dict):
        return {_camel(k): _camel_dict(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_camel_dict(v) for v in value]
    return value


def _add_years(value: date, years: int) -> date:
    """Add whole years to a date, clamping 29 February to 28 February."""
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


MTN_PATTERN = re.compile(r"^[0-9]{9}[A-Z]{3}$")

CORRECTION_SECTION_FIELDS: Dict[int, List[str]] = {
    1: ["generator"],
    2: ["generator"],
    3: ["generator"],
    4: ["transporters"],
    5: ["transporters"],
    6: ["designated_facility"],
    7: ["designated_facility"],
    8: ["wastes"],
    9: ["wastes"],
    10: ["wastes"],
    11: ["wastes"],
    12: ["additional_info"],
    13: ["additional_info"],
    14: ["generator"],
}


def _mk_address(address1: str, city: str, state_code: str, state_name: str, zip_code: str) -> Address:
    """Build an Address fixture."""
    return Address(
        address1=address1,
        city=city,
        state=StateCode(code=state_code, name=state_name),
        country=Country(code="US", name="United States"),
        zip=zip_code,
    )


def _mk_contact(name: str, email: str, company: str) -> Contact:
    """Build a Contact fixture."""
    parts = name.split()
    return Contact(
        first_name=parts[0][:38] if parts else "",
        last_name=parts[-1][:38] if parts else "",
        phone=Phone(number="804-555-0100"),
        email=email,
        company_name=company[:80],
    )


def _mk_handler(site_id: str, name: str, site_type: str, state_code: str, state_name: str,
                city: str, address1: str, zip_code: str, can_esign: bool = True,
                limited_esign: bool = True) -> Handler:
    """Build a Handler fixture."""
    return Handler(
        site_id=site_id,
        name=name,
        site_type=site_type,
        state_code=state_code,
        mailing_address=_mk_address(address1, city, state_code, state_name, zip_code),
        site_address=_mk_address(address1, city, state_code, state_name, zip_code),
        contact=_mk_contact(name, f"contact@{site_id.lower()}.example.com", name),
        registered=True,
        can_esign=can_esign,
        limited_esign=limited_esign,
        has_registered_emanifest_user=True,
        site_state=StateCode(code=state_code, name=state_name),
    )


def _seed_handlers() -> Dict[str, Handler]:
    """Seed the handler registry discoverable through search_handlers."""
    rows = [
        _mk_handler("VATESTGEN001", "Example LQG Site", "Generator", "VA", "Virginia", "Richmond", "1200 Industrial Parkway", "23231"),
        _mk_handler("VATESTGEN002", "Virginia Metalworks LLC", "Generator", "VA", "Virginia", "Petersburg", "88 Foundry Road", "23803", can_esign=False, limited_esign=True),
        _mk_handler("VATESTGEN003", "Richmond Plating Corp", "Generator", "VA", "Virginia", "Richmond", "45 Battery Street", "23224"),
        _mk_handler("VATEST000002", "Haulaway Environmental Transport", "Transporter", "VA", "Virginia", "Chester", "9 Rail Spur Lane", "23831"),
        _mk_handler("VATEST000003", "Interstate Waste Haulers", "Transporter", "VA", "Virginia", "Roanoke", "301 Freight Terminal Road", "24016"),
        _mk_handler("NYTEST000004", "Adirondack Haulage Inc", "Transporter", "NY", "New York", "Albany", "12 Canal Street", "12207"),
        _mk_handler("VAD000532119", "Virginia Environmental Services TSDF", "Tsdf", "VA", "Virginia", "Portsmouth", "7000 Recovery Way", "23703"),
        _mk_handler("MDD000020606", "Maryland Recovery Facility", "Tsdf", "MD", "Maryland", "Baltimore", "1500 Hawkins Point Road", "21226"),
        _mk_handler("VAB000000001", "Waste Brokerage Partners", "Broker", "VA", "Virginia", "Norfolk", "77 Commerce Street", "23510"),
        _mk_handler("CAD009999999", "Example California TSDF", "Tsdf", "CA", "California", "Wilmington", "2100 Pier Street", "90744"),
        _mk_handler("CAD009999995", "Delta Environmental Services", "Tsdf", "CA", "California", "Antioch", "5000 Wilbur Avenue", "94509"),
        _mk_handler("CAD009999998", "Pacific Reclamation Group", "Tsdf", "CA", "California", "Kettleman City", "35251 Old Skyline Road", "93239"),
        _mk_handler("CAD009999997", "Bay Area Treatment Facility", "Tsdf", "CA", "California", "Oakland", "1100 Embarcadero", "94606"),
    ]
    return {row.site_id: row for row in rows}


def _seed_site_profile() -> SiteProfile:
    """Seed the operating site's identity, capability and policy windows."""
    return SiteProfile(
        site_id="VATESTGEN001",
        site_name="Example LQG Site",
        site_type="Generator",
        mailing_address=_mk_address("1200 Industrial Parkway", "Richmond", "VA", "Virginia", "23231"),
        site_address=_mk_address("1200 Industrial Parkway", "Richmond", "VA", "Virginia", "23231"),
        contact=_mk_contact("Example LQG Site", "compliance@vatestgen001.example.com", "Example LQG Site"),
        emergency_phone=Phone(number="804-555-0199"),
        generator_size_category="LQG",
        epa_region=3,
        authorized_state="VA",
        can_esign=True,
        limited_esign=True,
        has_registered_emanifest_user=True,
        policy_windows=PolicyWindows(),
        today="2026-02-17",
    )


def _mk_sig_line(site_id: str, first: str, last: str) -> Signer:
    """Build a Signer fixture."""
    return Signer(
        user_id=f"{first}{last}RCRA".upper(),
        first_name=first,
        last_name=last,
        phone="804-555-0111",
        email=f"{first.lower()}.{last.lower()}@example.com",
        company_name=site_id,
        contact_type="Email",
    )


def _mk_signature(sig_id: str, mtn: str, site_id: str, site_type: str, order: int,
                  printed_name: str, day: str, first: str, last: str) -> Signature:
    """Build a Signature fixture."""
    return Signature(
        signature_id=sig_id,
        manifest_tracking_number=mtn,
        site_id=site_id,
        site_type=site_type,
        transporter_order=order,
        printed_signature_name=printed_name,
        printed_signature_date=f"{day}T12:00:00.000+0000",
        electronic_signature_date=f"{day}T14:05:00.000+0000",
        signature_type="QuickerSign",
        signature_method="QuickerSign",
        signer=_mk_sig_line(site_id, first, last),
        signer_role="Industry",
        human_readable_document=DocumentInfo(name="cor-tsdf.html", size=1346671, mime_type="TEXT_HTML"),
    )


def _seed_signatures() -> Dict[str, Signature]:
    """Seed the signature history of the shipped manifests."""
    rows = [
        _mk_signature("SIG-0001", "100034662ELC", "VATESTGEN001", "Generator", 0, "Priya Raman", "2026-01-05", "Priya", "Raman"),
        _mk_signature("SIG-0002", "100034662ELC", "VATEST000002", "Transporter", 1, "John Trucker Smith", "2026-01-06", "John", "Smith"),
        _mk_signature("SIG-0003", "100034662ELC", "VAD000532119", "Tsdf", 0, "Dana Reed", "2026-01-22", "Dana", "Reed"),
        _mk_signature("SIG-0004", "100034663ELC", "VATESTGEN001", "Generator", 0, "Priya Raman", "2025-12-20", "Priya", "Raman"),
        _mk_signature("SIG-0005", "100034663ELC", "VATEST000002", "Transporter", 1, "John Trucker Smith", "2025-12-21", "John", "Smith"),
        _mk_signature("SIG-0006", "100034666ELC", "VATESTGEN001", "Generator", 0, "Priya Raman", "2024-11-10", "Priya", "Raman"),
        _mk_signature("SIG-0007", "100034666ELC", "VATEST000002", "Transporter", 1, "John Trucker Smith", "2024-11-11", "John", "Smith"),
        _mk_signature("SIG-0008", "100034666ELC", "VAD000532119", "Tsdf", 0, "Dana Reed", "2024-11-20", "Dana", "Reed"),
    ]
    return {row.signature_id: row for row in rows}


def _line_one_acid() -> WasteLine:
    """A DOT-hazardous waste line used by the seeded shipments."""
    return WasteLine(
        line_number=1,
        dot_hazardous=True,
        epa_waste=True,
        br=False,
        pcb=False,
        dot_information=DotInformation(
            id_number=CodeDescription(code="UN3432", description="Waste Polychlorinated biphenyls, solid, 9, II"),
            printed_dot_information="UN3432, Waste Polychlorinated biphenyls, solid, 9, II",
        ),
        quantity=Quantity(
            container_number=123,
            container_type=CodeDescription(code="CF", description="Fiber or plastic boxes, cartons, cases"),
            quantity=456.0,
            unit_of_measurement=CodeDescription(code="K", description="Kilograms"),
        ),
        hazardous_waste=HazardousWaste(
            federal_waste_codes=[CodeDescription(code="D001", description="IGNITABLE WASTE")],
            tsdf_state_waste_codes=[],
            generator_state_waste_codes=[],
        ),
        management_method=CodeDescription(code="H010", description="METALS RECOVERY"),
    )


def _seed_manifests() -> Dict[str, Manifest]:
    """Seed the shipment ledger with a signed, an in-transit, a paper, a failed and a rejected manifest."""
    handlers = _seed_handlers()
    gen = handlers["VATESTGEN001"]
    haul = handlers["VATEST000002"].model_copy(update={"order": 1})
    tsdf = handlers["VAD000532119"]

    m1_line2 = WasteLine(
        line_number=2,
        dot_hazardous=False,
        epa_waste=True,
        br=True,
        pcb=False,
        waste_description="Spent concentrated acid from metal finishing",
        quantity=Quantity(
            container_number=77,
            container_type=CodeDescription(code="DM", description="Metal drums, barrels, kegs"),
            quantity=6500.0,
            unit_of_measurement=CodeDescription(code="K", description="Kilograms"),
        ),
        hazardous_waste=HazardousWaste(
            federal_waste_codes=[CodeDescription(code="D002", description="CORROSIVE WASTE")],
        ),
        management_method=CodeDescription(code="H039", description="OTHER RECOVERY OR RECLAMATION FOR REUSE"),
        br_info=BrInfo(
            density=123.0,
            density_unit_of_measurement=CodeDescription(code="1", description="lbs/gal"),
            form_code=CodeDescription(code="W103", description="SPENT CONCENTRATED ACID"),
            source_code=CodeDescription(code="G05", description="METAL FORMING AND TREATMENT"),
            waste_minimization_code=CodeDescription(code="A", description="No waste minimization"),
        ),
        discrepancy_residue_info=DiscrepancyResidueInfo(
            waste_quantity=True,
            waste_type=False,
            discrepancy_comments="6500 KG received against 7000 KG shipped",
            residue=False,
        ),
    )

    m2_line = WasteLine(
        line_number=1,
        dot_hazardous=True,
        epa_waste=True,
        br=True,
        pcb=False,
        dot_information=DotInformation(
            id_number=CodeDescription(code="UN1830", description="Waste Sulfuric acid, 8, II"),
            printed_dot_information="UN1830, Waste Sulfuric acid, 8, II",
        ),
        quantity=Quantity(
            container_number=45,
            container_type=CodeDescription(code="DM", description="Metal drums, barrels, kegs"),
            quantity=456.0,
            unit_of_measurement=CodeDescription(code="K", description="Kilograms"),
        ),
        hazardous_waste=HazardousWaste(
            federal_waste_codes=[CodeDescription(code="D002", description="CORROSIVE WASTE")],
        ),
        management_method=CodeDescription(code="H039", description="OTHER RECOVERY OR RECLAMATION FOR REUSE"),
        br_info=BrInfo(
            density=123.0,
            density_unit_of_measurement=CodeDescription(code="1", description="lbs/gal"),
            form_code=CodeDescription(code="W103", description="SPENT CONCENTRATED ACID"),
            source_code=CodeDescription(code="G05", description="METAL FORMING AND TREATMENT"),
            waste_minimization_code=CodeDescription(code="A", description="No waste minimization"),
        ),
    )

    m5_line = WasteLine(
        line_number=1,
        dot_hazardous=True,
        epa_waste=True,
        br=True,
        pcb=False,
        dot_information=DotInformation(
            id_number=CodeDescription(code="UN1263", description="Waste Paint related material, 3, II"),
            printed_dot_information="UN1263, Waste Paint related material, 3, II",
        ),
        quantity=Quantity(
            container_number=20,
            container_type=CodeDescription(code="DM", description="Metal drums, barrels, kegs"),
            quantity=800.0,
            unit_of_measurement=CodeDescription(code="K", description="Kilograms"),
        ),
        hazardous_waste=HazardousWaste(
            federal_waste_codes=[CodeDescription(code="D001", description="IGNITABLE WASTE")],
        ),
        management_method=CodeDescription(code="H010", description="METALS RECOVERY"),
        br_info=BrInfo(
            density=0.0,
            waste_minimization_code=CodeDescription(code="A", description="No waste minimization"),
        ),
    )

    m1 = Manifest(
        manifest_tracking_number="100034662ELC",
        status="SignedComplete",
        submission_type="FullElectronic",
        origin_type="Service",
        signature_status=True,
        generator=gen,
        designated_facility=tsdf,
        transporters=[haul],
        wastes=[_line_one_acid(), m1_line2],
        shipped_date="2026-01-05T00:00:00.000+0000",
        received_date="2026-01-22T00:00:00.000+0000",
        certified_date="2026-01-22T12:00:00.000+0000",
        certified_by=_mk_sig_line("VAD000532119", "Dana", "Reed"),
        discrepancy=True,
        created_date="2026-01-05T13:00:00.000+0000",
        updated_date="2026-01-22T13:00:00.000+0000",
    )

    m2 = Manifest(
        manifest_tracking_number="100034663ELC",
        status="InTransit",
        submission_type="FullElectronic",
        origin_type="Service",
        signature_status=False,
        generator=gen,
        designated_facility=tsdf,
        transporters=[haul],
        wastes=[m2_line],
        shipped_date="2025-12-20T00:00:00.000+0000",
        created_date="2025-12-20T09:15:00.000+0000",
        updated_date="2025-12-21T10:02:00.000+0000",
    )

    m3 = Manifest(
        manifest_tracking_number="100034664ELC",
        status="ReadyForSignature",
        submission_type="DataImage5Copy",
        origin_type="Service",
        signature_status=False,
        generator=gen,
        designated_facility=tsdf,
        transporters=[haul],
        wastes=[_line_one_acid()],
        shipped_date="2026-02-16T00:00:00.000+0000",
        printed_document=DocumentInfo(name="form-8700-22.pdf", size=408112, mime_type="APPLICATION_PDF"),
        mtn_validation_info=MtnValidationInfo(
            mtn_extraction_status="Completed",
            mtns_match=True,
            pdf_mtn="100034664ELC",
            pdf_mtn_unique=True,
            mtn_correct=True,
        ),
        created_date="2026-02-16T08:40:00.000+0000",
        updated_date="2026-02-16T08:41:00.000+0000",
    )

    m4 = Manifest(
        manifest_tracking_number="100034665ELC",
        status="MtnValidationFailed",
        submission_type="Image",
        origin_type="Service",
        signature_status=False,
        generator=gen,
        designated_facility=tsdf,
        wastes=[_line_one_acid()],
        shipped_date="2026-02-10T00:00:00.000+0000",
        printed_document=DocumentInfo(name="scanned_manifest.pdf", size=511234, mime_type="APPLICATION_PDF"),
        mtn_validation_info=MtnValidationInfo(
            mtn_extraction_status="Failed",
            mtns_match=False,
            pdf_mtn="100034667ELC",
            pdf_mtn_unique=True,
            mtn_correct=False,
            mtn_rerun_counter=1,
        ),
        created_date="2026-02-10T07:30:00.000+0000",
        updated_date="2026-02-10T07:44:00.000+0000",
    )

    m5 = Manifest(
        manifest_tracking_number="100034666ELC",
        status="SignedComplete",
        submission_type="FullElectronic",
        origin_type="Service",
        is_public=True,
        signature_status=True,
        generator=gen,
        designated_facility=tsdf,
        transporters=[haul],
        wastes=[m5_line],
        shipped_date="2024-11-10T00:00:00.000+0000",
        received_date="2024-11-20T00:00:00.000+0000",
        certified_date="2024-11-20T12:00:00.000+0000",
        certified_by=_mk_sig_line("VAD000532119", "Dana", "Reed"),
        rejection=True,
        rejection_info=RejectionInfo(
            transporter_on_site=True,
            rejection_type="PartialReject",
            alternate_designated_facility_type="Generator",
            alternate_designated_facility=gen,
            generator_electronic_signature=_mk_sig_line("VATESTGEN001", "Priya", "Raman"),
            rejection_comments="Two drums contained free liquid and were not acceptable at this facility.",
            rejected_line_numbers=[1],
        ),
        additional_info=AdditionalInfo(handling_instructions="Return rejected drums to the generator for bulking."),
        created_date="2024-11-10T06:20:00.000+0000",
        updated_date="2024-11-20T15:10:00.000+0000",
    )

    return {m.manifest_tracking_number: m for m in [m1, m2, m3, m4, m5]}


def _seed_discrepancy_reports() -> Dict[str, DiscrepancyReport]:
    """Seed the open quantity discrepancy on the first shipment."""
    report = DiscrepancyReport(
        report_id="DR-0001",
        manifest_tracking_number="100034662ELC",
        receiving_facility_id="VAD000532119",
        discrepancy_types=["QUANTITY"],
        discovered_date="2026-01-22",
        resolution_due_date="2026-02-11",
        reconciliation_attempts=[
            ReconciliationAttempt(
                party="Generator",
                contacted_date="2026-01-29",
                outcome="Generator disputes the shortfall; no agreement reached",
            )
        ],
        resolved=False,
        resolution_notes="",
        status="REPORT_OVERDUE",
    )
    return {report.report_id: report}


def _seed_exception_reports() -> Dict[str, ExceptionReport]:
    """Seed the live 45/60-day obligation of the in-transit shipment."""
    report = ExceptionReport(
        exception_report_id="ER-0001",
        manifest_tracking_number="100034663ELC",
        basis_date="2025-12-20",
        followup_due_date="2026-02-03",
        followup_contacts=[],
        submission_due_date="2026-02-18",
        submitted_date="",
        cover_letter="",
        manifest_copy_attached=False,
        days_late=0,
        status="FOLLOWUP_OVERDUE",
    )
    return {report.exception_report_id: report}


def _seed_versions() -> Dict[str, ManifestVersion]:
    """Seed the signed version of each completed or signed shipment."""
    rows = [
        ManifestVersion(
            version_id="MV-0001",
            manifest_tracking_number="100034662ELC",
            version_number=1,
            version_status="Signed",
            active=True,
            ppc_status="DataQaCompleted",
            electronic_signature=ElectronicSignature(
                signer=_mk_sig_line("VAD000532119", "Dana", "Reed"),
                signature_date="2026-01-22T12:00:00.000+0000",
                human_readable_document=DocumentInfo(name="human-readable.html", size=1346671, mime_type="TEXT_HTML"),
            ),
            epa_site_id="VAD000532119",
            created_date="2026-01-05T13:00:00.000+0000",
            updated_date="2026-01-22T14:05:00.000+0000",
            updated_by="DANAREEDRCRA",
        ),
        ManifestVersion(
            version_id="MV-0002",
            manifest_tracking_number="100034663ELC",
            version_number=1,
            version_status="Signed",
            active=True,
            ppc_status="DataQaCompleted",
            electronic_signature=ElectronicSignature(
                signer=_mk_sig_line("VATEST000002", "John", "Smith"),
                signature_date="2025-12-21T12:00:00.000+0000",
                human_readable_document=DocumentInfo(name="human-readable.html", size=1346671, mime_type="TEXT_HTML"),
            ),
            epa_site_id="VATEST000002",
            created_date="2025-12-20T09:15:00.000+0000",
            updated_date="2025-12-21T10:02:00.000+0000",
            updated_by="JOHNSMITHRCRA",
        ),
        ManifestVersion(
            version_id="MV-0003",
            manifest_tracking_number="100034666ELC",
            version_number=1,
            version_status="Signed",
            active=True,
            ppc_status="DataQaCompleted",
            electronic_signature=ElectronicSignature(
                signer=_mk_sig_line("VAD000532119", "Dana", "Reed"),
                signature_date="2024-11-20T12:00:00.000+0000",
                human_readable_document=DocumentInfo(name="human-readable.html", size=1346671, mime_type="TEXT_HTML"),
            ),
            epa_site_id="VAD000532119",
            created_date="2024-11-10T06:20:00.000+0000",
            updated_date="2024-11-20T15:10:00.000+0000",
            updated_by="DANAREEDRCRA",
        ),
    ]
    return {row.version_id: row for row in rows}


def _seed_counters() -> Dict[str, int]:
    """Seed the ID allocators; each value is the next identifier to issue."""
    return {
        "manifest_tracking_number": 100034667,
        "report": 1,
        "signature": 9,
        "discrepancy_report": 2,
        "exception_report": 2,
        "correction_request": 1,
        "manifest_version": 4,
    }


def _seed_reference_tables() -> Dict[str, List[ReferenceRow]]:
    """Seed every controlled code list consumed by the validation tools."""
    tables: Dict[str, List[ReferenceRow]] = {}

    tables["federal_waste_codes"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("D001", "IGNITABLE WASTE"),
            ("D002", "CORROSIVE WASTE"),
            ("D003", "REACTIVE WASTE"),
            ("D004", "ARSENIC"),
            ("D005", "BARIUM"),
            ("D006", "CADMIUM"),
            ("D007", "CHROMIUM"),
            ("D008", "LEAD"),
            ("D009", "MERCURY"),
            ("D010", "SELENIUM"),
            ("D011", "SILVER"),
            ("D018", "BENZENE"),
            ("D022", "CARBON TETRACHLORIDE"),
            ("D035", "METHYL ETHYL KETONE"),
            ("F001", "SPENT HALOGENATED SOLVENTS USED IN DEGREASING"),
            ("F003", "SPENT NONHALOGENATED SOLVENTS (XYLENE, ACETONE, ETHYL ACETATE, ...)"),
            ("F005", "SPENT NONHALOGENATED SOLVENTS (TOLUENE, METHYL ETHYL KETONE, ...)"),
            ("F006", "WASTEWATER TREATMENT SLUDGES FROM ELECTROPLATING OPERATIONS"),
            ("U002", "ACETONE (I,T)"),
            ("U080", "METHYLENE CHLORIDE"),
            ("U122", "FORMALDEHYDE"),
            ("U134", "HYDROFLUORIC ACID (T,C)"),
            ("U154", "METHANOL (I)"),
            ("U220", "TOLUENE"),
            ("U228", "TRICHLOROETHYLENE"),
        ]
    ]

    tables["state_waste_codes"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("VA001", "VIRGINIA: SPENT INDUSTRIAL SOLVENTS"),
            ("VA002", "VIRGINIA: PETROLEUM-CONTAMINATED SOIL"),
            ("VA003", "VIRGINIA: SPENT PICKLING LIQUOR"),
            ("MD001", "MARYLAND: OIL-CONTAMINATED DEBRIS"),
            ("MD002", "MARYLAND: SPENT CAUSTIC CLEANING SOLUTIONS"),
            ("CA001", "CALIFORNIA: LISTED ACID WASTE"),
            ("CA002", "CALIFORNIA: LISTED SOLVENT WASTE"),
            ("NY001", "NEW YORK: STATE-LISTED SOLVENT WASTE"),
        ]
    ]

    tables["container_type_codes"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("BA", "Burlap, cloth, paper, or plastic bags"),
            ("DT", "Dump truck"),
            ("CF", "Fiber or plastic boxes, cartons, cases"),
            ("DW", "Wooden drums, barrels, kegs"),
            ("CM", "Metal boxes, cartons, cases (including roll offs)"),
            ("HG", "Hopper or gondola cars"),
            ("CW", "Wooden boxes, cartons, cases"),
            ("TC", "Tank cars"),
            ("CY", "Cylinders"),
            ("TP", "Portable tanks"),
            ("DF", "Fiberboard or plastic drums, barrels, kegs"),
            ("TT", "Cargo tanks (tank trucks)"),
            ("DM", "Metal drums, barrels, kegs"),
        ]
    ]

    tables["quantity_units_of_measurement"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("P", "Pounds"),
            ("T", "Tons (2000 Pounds)"),
            ("K", "Kilograms"),
            ("M", "Metric Tons (1000 Kilograms)"),
            ("G", "Gallons"),
            ("L", "Liters"),
            ("Y", "Cubic Yards"),
            ("N", "Cubic Meters"),
        ]
    ]

    tables["management_method_codes"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("H010", "METALS RECOVERY"),
            ("H020", "SOLVENTS RECOVERY"),
            ("H030", "RECOVERY OF OIL AND OIL PRODUCTS"),
            ("H039", "OTHER RECOVERY OR RECLAMATION FOR REUSE"),
            ("H040", "INCINERATION"),
            ("H050", "ENERGY RECOVERY"),
            ("H061", "FUEL BLENDING"),
            ("H081", "CHEMICAL TREATMENT"),
            ("H100", "PHYSICAL TREATMENT"),
            ("H111", "STABILIZATION"),
            ("H121", "NEUTRALIZATION"),
            ("H122", "PRECIPITATION"),
            ("H132", "LANDFILL (WITH PRIOR TREATMENT AND/OR STABILIZATION)"),
            ("H141", "OTHER TREATMENT"),
            ("H200", "DEEPWELL OR UNDERGROUND INJECTION"),
        ]
    ]

    tables["submission_types"] = [
        ReferenceRow(code="FullElectronic", description="Electronic manifest; MTN generated by the service; initial status Pending or Scheduled"),
        ReferenceRow(code="Hybrid", description="Electronic manifest with an uploaded copy; MTN generated by the service; initial status Pending or Scheduled"),
        ReferenceRow(code="DataImage5Copy", description="Data plus scanned image; caller-supplied MTN and printed document; initial status ReadyForSignature"),
        ReferenceRow(code="Image", description="Scanned image only; caller-supplied MTN and printed document; initial status ReadyForSignature"),
    ]

    tables["manifest_statuses"] = [
        ReferenceRow(code="NotAssigned", description="No MTN has been assigned to the record", searchable=False, terminal=False),
        ReferenceRow(code="Pending", description="Saved and awaiting signature or schedule", searchable=True, terminal=False),
        ReferenceRow(code="Scheduled", description="Scheduled for shipment", searchable=True, terminal=False),
        ReferenceRow(code="InTransit", description="Accepted by the initial transporter and in transit", searchable=True, terminal=False),
        ReferenceRow(code="ReadyForSignature", description="Paper or hybrid record awaiting signatures", searchable=True, terminal=False),
        ReferenceRow(code="Signed", description="Signed by at least one party, awaiting remaining signatures", searchable=True, terminal=False),
        ReferenceRow(code="SignedComplete", description="Signed by every required party", searchable=True, terminal=True),
        ReferenceRow(code="Corrected", description="A corrected version is the active record", searchable=True, terminal=False),
        ReferenceRow(code="UnderCorrection", description="A state correction is in progress", searchable=True, terminal=False),
        ReferenceRow(code="MtnValidationFailed", description="The MTN extracted from the uploaded form does not match", searchable=True, terminal=False),
    ]

    tables["site_types"] = [
        ReferenceRow(code="Generator", description="Generator site"),
        ReferenceRow(code="Transporter", description="Transporter site"),
        ReferenceRow(code="Tsdf", description="Treatment, storage or disposal facility"),
        ReferenceRow(code="Broker", description="Waste broker"),
    ]

    tables["signature_types"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("NotSigned", "No signature recorded"),
            ("TypedName", "Typed name signature"),
            ("QuickSign", "Quick signature by a preparer user"),
            ("CROMERRSign", "CROMERR electronic signature"),
            ("QuickerSign", "Quicker signature by a registered user"),
        ]
    ]

    tables["signature_methods"] = [
        ReferenceRow(code="QuickerSign", description="Quicker Sign; available for electronic manifests only"),
        ReferenceRow(code="QuickSign", description="Quick Sign by a preparer user"),
    ]

    tables["signer_roles"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("Industry", "Industry user"),
            ("State", "State agency user"),
            ("PPC", "PPC contractor user"),
            ("EPA", "EPA user"),
        ]
    ]

    tables["rejection_types"] = [
        ReferenceRow(code="FullReject", description="The entire load was rejected"),
        ReferenceRow(code="PartialReject", description="Part of the load was rejected"),
    ]

    tables["alternate_designated_facility_types"] = [
        ReferenceRow(code="Generator", description="The waste returns to the original generator"),
        ReferenceRow(code="Tsdf", description="The waste is forwarded to another TSDF"),
    ]

    tables["new_manifest_destinations"] = [
        ReferenceRow(code="OriginalGenerator", description="The new manifest ships the waste back to the original generator"),
        ReferenceRow(code="Tsdf", description="The new manifest ships the waste to a TSDF"),
    ]

    tables["ppc_statuses"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("Draft", "Draft"),
            ("PendingDataEntry", "Pending data entry"),
            ("DataEntryInProgress", "Data entry in progress"),
            ("PendingDataQc", "Pending data quality control"),
            ("PendingDataQa", "Pending data quality assurance"),
            ("DataQaCompleted", "Data QA completed"),
            ("PendingIndustryCorrections", "Pending industry corrections"),
            ("IndustryCorrected", "Industry corrected"),
        ]
    ]

    tables["lock_reasons"] = [
        ReferenceRow(code="AsyncSign", description="The manifest is in the asynchronous signing queue"),
        ReferenceRow(code="EpaChangeBiller", description="EPA is changing the billing party"),
        ReferenceRow(code="EpaCorrection", description="EPA or a state agency is correcting the manifest"),
    ]

    tables["correction_request_statuses"] = [
        ReferenceRow(code="NotSent", description="The request has not been sent to the industry"),
        ReferenceRow(code="Sent", description="The request has been sent to the industry"),
        ReferenceRow(code="IndustryResponded", description="The industry has responded"),
        ReferenceRow(code="Cancelled", description="The request was cancelled"),
    ]

    tables["generator_size_categories"] = [
        ReferenceRow(code="LQG", description="Large Quantity Generator: generates 1000 kg/month or more of hazardous waste"),
        ReferenceRow(code="SQG", description="Small Quantity Generator: generates more than 100 kg and less than 1000 kg/month"),
        ReferenceRow(code="VSQG", description="Very Small Quantity Generator: generates 100 kg/month or less"),
    ]

    tables["dot_hazard_classes"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("1", "Explosives"),
            ("2", "Gases"),
            ("3", "Flammable and combustible liquids"),
            ("4", "Flammable solids, spontaneously combustible and dangerous when wet"),
            ("5", "Oxidizers and organic peroxides"),
            ("6", "Toxic and infectious substances"),
            ("7", "Radioactive materials"),
            ("8", "Corrosives"),
            ("9", "Miscellaneous hazardous materials"),
        ]
    ]

    tables["dot_id_numbers"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("UN3432", "Waste Polychlorinated biphenyls, solid, 9, II"),
            ("NA1993", "Waste Diesel fuel, 3, III"),
            ("UN3210", "Waste Chlorates, inorganic, aqueous solution, n.o.s, 5.1, II"),
            ("UN1988", "Waste Aldehydes, flammable, toxic, n.o.s., (technical name), 3, I, RQ(rq description)"),
            ("UN1090", "Waste Acetone, 3, II"),
            ("UN1263", "Waste Paint related material, 3, II"),
            ("UN1230", "Waste Methanol, 3, II"),
            ("UN1830", "Waste Sulfuric acid, 8, II"),
            ("UN1789", "Waste Hydrochloric acid, 8, II"),
            ("UN2810", "Waste Toxic liquid, organic, n.o.s., 6.1, III"),
            ("UN3077", "Waste Environmentally hazardous substances, solid, n.o.s., 9, III"),
            ("UN3082", "Waste Environmentally hazardous substances, liquid, n.o.s., 9, III"),
            ("UN2924", "Waste Flammable liquid, corrosive, n.o.s., 3, 8, II"),
            ("UN1268", "Waste Petroleum distillates, n.o.s., 3, III"),
            ("UN1759", "Waste Corrosive solid, n.o.s., 8, II"),
        ]
    ]

    tables["manifest_tracking_number_suffixes"] = [
        ReferenceRow(code=c, description=d) for c, d in [
            ("ELC", "Issued by the US EPA e-Manifest system"),
            ("VAD", "Issued by the Virginia Department of Environmental Quality"),
            ("MDD", "Issued by the Maryland Department of the Environment"),
            ("PAD", "Issued by the Pennsylvania Department of Environmental Protection"),
            ("NYD", "Issued by the New York State Department of Environmental Conservation"),
            ("CAD", "Issued by the California Department of Toxic Substances Control"),
            ("TXD", "Issued by the Texas Commission on Environmental Quality"),
            ("OHD", "Issued by Ohio EPA"),
            ("ILD", "Issued by the Illinois Environmental Protection Agency"),
            ("MAD", "Issued by the Massachusetts Department of Environmental Protection"),
            ("NJD", "Issued by the New Jersey Department of Environmental Protection"),
            ("GAD", "Issued by the Georgia Environmental Protection Division"),
            ("WAD", "Issued by the Washington State Department of Ecology"),
        ]
    ]

    tables["deadline_rules"] = [
        ReferenceRow(code="DELIVERY_FOLLOWUP", description="Contact the initial transporter and/or the designated facility for the signed return copy",
                     regulation="40 CFR 262.42(a)(1)", window_days=45, basis="waste accepted by the initial transporter"),
        ReferenceRow(code="EXCEPTION_REPORT", description="Submit the exception report with the manifest copy and an explanation of the efforts taken",
                     regulation="40 CFR 262.42(a)(2)/(b)", window_days=60, basis="waste accepted by the initial transporter"),
        ReferenceRow(code="DISCREPANCY_RESOLUTION", description="Resolve a significant discrepancy with the generator or transporter",
                     regulation="40 CFR 264.72(d)", window_days=20, basis="date the designated facility received the waste"),
        ReferenceRow(code="DISCREPANCY_REPORT", description="File the discrepancy report through e-Manifest",
                     regulation="40 CFR 264.72(d); e-Manifest FAQ 7", window_days=20, basis="date the designated facility received the waste"),
        ReferenceRow(code="BIENNIAL_REPORT", description="Submit EPA Form 8700-13 A/B for the reporting year",
                     regulation="40 CFR 262.41(a)", window_days=0, basis="March 1 of the year following the reporting year"),
        ReferenceRow(code="RECORD_RETENTION", description="Retain the signed manifest and its records",
                     regulation="40 CFR 262.40", window_days=0, basis="date the manifest was signed by the designated facility"),
        ReferenceRow(code="CORRECTION_RESPONSE", description="Answer the state agency's correction request",
                     regulation="40 CFR 264.71 / state program", window_days=30, basis="correction request date"),
    ]

    return tables


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class HazardousWasteManifestDeskState(DomainModel):
    """Complete state of the environmental-compliance desk."""

    current_time: str = Field(default="2026-02-17T14:00:00.000+0000", description="Current simulated timestamp, ISO-8601")
    site_profile: SiteProfile = Field(default_factory=_seed_site_profile, description="Identity and policy of the operating site")
    handlers: Dict[str, Handler] = Field(default_factory=_seed_handlers, description="Handler registry keyed by EPA site ID")
    manifests: Dict[str, Manifest] = Field(default_factory=_seed_manifests, description="Manifest ledger keyed by MTN")
    signatures: Dict[str, Signature] = Field(default_factory=_seed_signatures, description="Chain-of-custody signatures keyed by signature id")
    discrepancy_reports: Dict[str, DiscrepancyReport] = Field(default_factory=_seed_discrepancy_reports, description="Discrepancy reports keyed by report id")
    exception_reports: Dict[str, ExceptionReport] = Field(default_factory=_seed_exception_reports, description="Exception reports keyed by report id")
    correction_requests: Dict[str, CorrectionRequest] = Field(default_factory=dict, description="State correction requests keyed by request id")
    manifest_versions: Dict[str, ManifestVersion] = Field(default_factory=_seed_versions, description="Correction version chain keyed by version id")
    biennial_reports: Dict[str, BiennialReport] = Field(default_factory=dict, description="Biennial reports keyed by report id")
    reference_tables: Dict[str, List[ReferenceRow]] = Field(default_factory=_seed_reference_tables, description="Controlled code lists")
    counters: Dict[str, int] = Field(default_factory=_seed_counters, description="Deterministic ID allocators; each value is the next id")


DATABASE_SCHEMA = [
    StateCode,
    Country,
    Address,
    Phone,
    Contact,
    Signer,
    DocumentInfo,
    CodeDescription,
    Comment,
    PolicyWindows,
    SiteProfile,
    Handler,
    DotInformation,
    Quantity,
    HazardousWaste,
    BrInfo,
    PcbInfo,
    DiscrepancyResidueInfo,
    WasteAdditionalInfo,
    WasteLine,
    PaperSignature,
    RejectionInfo,
    ImportGenerator,
    PortOfEntry,
    ImportInfo,
    ExportInfo,
    AdditionalInfo,
    CorrectionInfo,
    MtnValidationInfo,
    Manifest,
    Signature,
    ReconciliationAttempt,
    DiscrepancyReport,
    FollowupContact,
    ExceptionReport,
    CorrectionSection,
    CorrectionRequest,
    ElectronicSignature,
    ManifestVersion,
    BiennialReportLine,
    BiennialReport,
    ReferenceRow,
    Deadline,
    HazardousWasteManifestDeskState,
]


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/site_profile",
        "/handlers",
        "/manifests",
        "/signatures",
        "/discrepancy_reports",
        "/exception_reports",
        "/correction_requests",
        "/manifest_versions",
        "/biennial_reports",
        "/reference_tables",
    ],
    "advance": [
        "/handlers",
        "/manifests",
        "/signatures",
        "/discrepancy_reports",
        "/exception_reports",
        "/correction_requests",
        "/manifest_versions",
        "/biennial_reports",
    ],
    "protected": [
        "/site_profile/site_id",
        "/site_profile/site_type",
        "/site_profile/authorized_state",
        "/site_profile/policy_windows",
        "/site_profile/today",
        "/counters",
        "/reference_tables",
    ],
    "collections": {
        "/handlers": {"key": "site_id"},
        "/manifests": {
            "key": "manifest_tracking_number",
            "counter": "/counters/manifest_tracking_number",
            "counter_pattern": r"^([0-9]{9})[A-Z]{3}$",
            "counter_offset": 1,
        },
        "/signatures": {"key": "signature_id", "counter": "/counters/signature", "counter_prefix": "SIG-", "counter_offset": 1},
        "/discrepancy_reports": {"key": "report_id", "counter": "/counters/discrepancy_report", "counter_prefix": "DR-", "counter_offset": 1},
        "/exception_reports": {"key": "exception_report_id", "counter": "/counters/exception_report", "counter_prefix": "ER-", "counter_offset": 1},
        "/correction_requests": {"key": "correction_request_id", "counter": "/counters/correction_request", "counter_prefix": "CR-", "counter_offset": 1},
        "/manifest_versions": {"key": "version_id", "counter": "/counters/manifest_version", "counter_prefix": "MV-", "counter_offset": 1},
        "/biennial_reports": {"key": "report_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate the domain invariants of an authored state transition.

    Args:
        before: the state before the edit as a plain dictionary.
        after: the state after the edit as a plain dictionary.
        mode: either "seed" or "advance".

    Returns:
        None. Raises ValueError when the transition breaks a domain invariant.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}")
    if not isinstance(after, dict) or "site_profile" not in after or "manifests" not in after:
        raise ValueError("state must carry a site_profile and a manifest ledger")

    manifests = after.get("manifests") or {}
    handlers = after.get("handlers") or {}
    signatures = after.get("signatures") or {}
    requests = after.get("correction_requests") or {}
    versions = after.get("manifest_versions") or {}
    discrepancies = after.get("discrepancy_reports") or {}
    exceptions = after.get("exception_reports") or {}
    biennials = after.get("biennial_reports") or {}

    def require(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError(message)

    profile = after.get("site_profile") or {}
    require(bool(profile.get("site_id")), "site_profile must keep its EPA site id identity")
    require(profile.get("site_type") == "Generator", "the operating site is always the Generator")

    for handler_id, handler in handlers.items():
        require(handler.get("site_id") == handler_id,
                f"handler {handler_id} carries a conflicting identity copy {handler.get('site_id')!r}")
    for mtn, manifest in manifests.items():
        require(manifest.get("manifest_tracking_number") == mtn,
                f"manifest {mtn} carries a conflicting MTN copy {manifest.get('manifest_tracking_number')!r}")
    for rid, report in discrepancies.items():
        require(report.get("report_id") == rid, f"discrepancy report {rid} carries a conflicting id copy")
        require(report.get("manifest_tracking_number") in manifests,
                f"discrepancy report {rid} references an unknown manifest")
    for rid, report in exceptions.items():
        require(report.get("exception_report_id") == rid, f"exception report {rid} carries a conflicting id copy")
        require(report.get("manifest_tracking_number") in manifests,
                f"exception report {rid} references an unknown manifest")
    for vid, version in versions.items():
        require(version.get("version_id") == vid, f"manifest version {vid} carries a conflicting id copy")
        require(version.get("manifest_tracking_number") in manifests,
                f"manifest version {vid} references an unknown manifest")
    for rid, report in biennials.items():
        require(report.get("report_id") == rid, f"biennial report {rid} carries a conflicting id copy")
        require(int(report.get("reporting_year") or 0) > 0, f"biennial report {rid} has no reporting year")

    for signature_id, signature in signatures.items():
        require(signature.get("manifest_tracking_number") in manifests,
                f"signature {signature_id} references unknown manifest {signature.get('manifest_tracking_number')!r}")
        require(bool(signature.get("site_id")), f"signature {signature_id} has no signing site")
        if signature.get("site_type") == "Transporter":
            require(int(signature.get("transporter_order") or 0) >= 1,
                    f"transporter signature {signature_id} has no transporter order")

    for rid, request in requests.items():
        mtn = request.get("manifest_tracking_number")
        manifest = manifests.get(mtn)
        require(manifest is not None, f"correction request {rid} references an unknown manifest")
        require(rid in (manifest.get("correction_requests") or []),
                f"manifest {mtn} does not link correction request {rid}")
        require(bool(request.get("correction_request_date")),
                f"correction request {rid} has no request date")

    for mtn, manifest in manifests.items():
        for rid in manifest.get("correction_requests") or []:
            require(rid in requests, f"manifest {mtn} references unknown correction request {rid}")
            require(requests[rid].get("manifest_tracking_number") == mtn,
                    f"correction request {rid} belongs to a different manifest")
        orders = sorted(int(t.get("order") or 0) for t in manifest.get("transporters") or [])
        require(orders == list(range(1, len(orders) + 1)),
                f"manifest {mtn} transporter orders must be a contiguous 1..n sequence")
        if manifest.get("rejection"):
            require(manifest.get("rejection_info") is not None,
                    f"manifest {mtn} is rejected but carries no rejection info")
        if manifest.get("signature_status"):
            require(bool(manifest.get("certified_date")) and manifest.get("certified_by") is not None,
                    f"manifest {mtn} reports a completed signature without certification details")
        if manifest.get("discrepancy"):
            flagged = False
            for line in manifest.get("wastes") or []:
                info = line.get("discrepancy_residue_info") or {}
                if info.get("waste_quantity") or info.get("waste_type") or info.get("residue"):
                    flagged = True
            require(flagged, f"manifest {mtn} is flagged discrepant but no waste line carries the flag")
        if manifest.get("status") == "UnderCorrection":
            require(manifest.get("locked") is True and manifest.get("lock_reason") == "EpaCorrection",
                    f"manifest {mtn} is under correction but is not locked for EPA correction")
        if manifest.get("contains_previous_reject_or_residue"):
            info = manifest.get("additional_info") or {}
            require(bool(info.get("original_manifest_tracking_numbers")) and bool(info.get("new_manifest_destination")),
                    f"forwarding manifest {mtn} must name its original manifests and its destination")
            for original in info.get("original_manifest_tracking_numbers") or []:
                require(original in manifests,
                        f"forwarding manifest {mtn} references unknown original manifest {original}")

    if mode != "advance":
        return

    for signature_id, previous in (before.get("signatures") or {}).items():
        require(signature_id in signatures, f"signature {signature_id} was deleted from the ledger")
        require(signatures[signature_id] == previous, f"signature {signature_id} was altered after the fact")
    if before.get("reference_tables"):
        require(after.get("reference_tables") == before.get("reference_tables"),
                "reference tables cannot be rewritten")
    for mtn, previous in (before.get("manifests") or {}).items():
        current = manifests.get(mtn)
        if current is None:
            require(previous.get("status") in ("NotAssigned", "Pending"),
                    f"manifest {mtn} may only be removed while it is a draft")
            continue
        if previous.get("signature_status"):
            require(current.get("signature_status") is True and current.get("certified_date") == previous.get("certified_date"),
                    f"manifest {mtn} lost its completed certification history")
        if previous.get("rejection"):
            require(current.get("rejection") is True, f"manifest {mtn} lost its rejection record")
    for rid, previous in (before.get("discrepancy_reports") or {}).items():
        current = discrepancies.get(rid)
        require(current is not None, f"discrepancy report {rid} was deleted")
        if previous.get("submitted_date"):
            require(current.get("submitted_date") == previous.get("submitted_date"),
                    f"filed discrepancy report {rid} was altered")
    for rid, previous in (before.get("exception_reports") or {}).items():
        current = exceptions.get(rid)
        if previous.get("submitted_date"):
            require(current is not None and current.get("submitted_date") == previous.get("submitted_date"),
                    f"filed exception report {rid} was altered or deleted")
    for rid, previous in (before.get("biennial_reports") or {}).items():
        current = biennials.get(rid)
        if previous.get("submitted_date"):
            require(current is not None and current.get("submitted_date") == previous.get("submitted_date"),
                    f"filed biennial report {rid} was altered or deleted")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class HazardousWasteManifestDesk:
    """Chain-of-custody ledger for RCRA hazardous-waste shipments through e-Manifest."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HazardousWasteManifestDeskState(**config)

    # ------------------------------------------------------------------
    # private helpers
    # ------------------------------------------------------------------
    def _today(self) -> date:
        return date.fromisoformat(self.config.site_profile.today)

    def _now(self) -> str:
        return self.config.current_time

    @staticmethod
    def _to_date(value) -> Optional[date]:
        if value is None:
            return None
        text = str(value).strip()
        if len(text) < 10:
            return None
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None

    @staticmethod
    def _noon(value) -> Optional[str]:
        parsed = HazardousWasteManifestDesk._to_date(value)
        if parsed is None:
            return None
        return f"{parsed.isoformat()}T12:00:00.000+0000"

    def _next_id(self, key: str, prefix: str, width: int) -> str:
        value = int(self.config.counters.get(key, 1))
        self.config.counters[key] = value + 1
        return f"{prefix}{value:0{width}d}"

    def _report_id(self) -> str:
        """Peek at the next report identifier without consuming the counter."""
        value = int(self.config.counters.get("report", 1))
        return f"RPT-{value:06d}"

    def _commit_report_id(self) -> str:
        """Consume the next report identifier; only called once a write is committed."""
        value = int(self.config.counters.get("report", 1))
        self.config.counters["report"] = value + 1
        return f"RPT-{value:06d}"

    def _generate_mtn(self) -> str:
        value = int(self.config.counters.get("manifest_tracking_number", 100000001))
        while True:
            mtn = f"{value:09d}ELC"
            value += 1
            if mtn not in self.config.manifests:
                self.config.counters["manifest_tracking_number"] = value
                return mtn

    def _table(self, name: str) -> List[ReferenceRow]:
        return self.config.reference_tables.get(name, [])

    def _codes(self, name: str) -> List[str]:
        return [row.code for row in self._table(name)]

    def _describe(self, name: str, code: str) -> str:
        for row in self._table(name):
            if row.code == code:
                return row.description
        return ""

    def _signatures_for(self, mtn: str) -> List[Signature]:
        rows = [s for s in self.config.signatures.values() if s.manifest_tracking_number == mtn]
        return sorted(rows, key=lambda s: s.signature_id)

    def _edit_refusal(self, manifest: Manifest) -> Optional[dict]:
        """Refuse free-form edits once a manifest has entered the chain of custody.

        Args:
            manifest: the manifest targeted by the edit.

        Returns:
            A refusal payload, or None when the manifest may still be edited freely.
        """
        if manifest.status == "UnderCorrection":
            return None
        if manifest.signature_status or manifest.status in ("Signed", "InTransit", "SignedComplete", "Corrected"):
            return {
                "error": "MANIFEST_NOT_EDITABLE",
                "message": "A signed manifest can only be changed through the state correction workflow "
                           "(record_correction_request then submit_manifest_correction)",
                "manifest_tracking_number": manifest.manifest_tracking_number,
                "status": manifest.status,
            }
        return None

    def _exception_report_for(self, mtn: str) -> Optional[ExceptionReport]:
        for report in self.config.exception_reports.values():
            if report.manifest_tracking_number == mtn:
                return report
        return None

    def _discrepancy_report_for(self, mtn: str) -> Optional[DiscrepancyReport]:
        candidates = [r for r in self.config.discrepancy_reports.values() if r.manifest_tracking_number == mtn]
        return sorted(candidates, key=lambda r: r.report_id)[0] if candidates else None

    def _bucket(self, due: date, today: date, met: bool):
        days = (due - today).days
        if met:
            return days, "MET"
        if days < 0:
            return days, "OVERDUE"
        if days <= 7:
            return days, "DUE_SOON"
        return days, "SCHEDULED"

    def _is_public(self, manifest: Manifest) -> bool:
        basis = self._to_date(manifest.certified_date)
        if basis is None:
            return False
        window = self.config.site_profile.policy_windows.public_disclosure_days
        return self._today() >= basis + timedelta(days=window)

    def _retention_due(self, manifest: Manifest) -> Optional[date]:
        basis = self._to_date(manifest.certified_date)
        if basis is None:
            return None
        return _add_years(basis, self.config.site_profile.policy_windows.retention_years)

    @staticmethod
    def _canon_time(value: str) -> str:
        """Normalise an incoming timestamp or date to the stored ISO-8601 shape."""
        text = str(value).strip()
        if len(text) == 10:
            return f"{text}T00:00:00.000+0000"
        return text.replace("Z", "+0000")

    @staticmethod
    def _clean(raw) -> dict:
        if not isinstance(raw, dict):
            return {}
        return {_snake(k): v for k, v in raw.items()}

    @staticmethod
    def _string_list(value) -> List[str]:
        """Coerce a user-supplied value into a list of strings; non-list input yields an empty list."""
        if not isinstance(value, list):
            return []
        return [str(item) for item in value]

    @staticmethod
    def _document_info(raw: dict) -> DocumentInfo:
        """Build document metadata from a user-supplied mapping, coercing the size safely."""
        try:
            size = int(raw.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        return DocumentInfo(
            name=str(raw.get("name") or ""),
            size=max(0, size),
            mime_type=str(raw.get("mime_type") or "APPLICATION_PDF"),
        )

    def _handler_from_raw(self, raw, default_type: str = "") -> Optional[Handler]:
        data = self._clean(raw)
        site_id = str(data.get("site_id") or "").strip()
        if not site_id:
            return None
        base = self.config.handlers.get(site_id)
        if base is not None:
            record = base.model_dump()
        else:
            prefix = site_id[:2] if len(site_id) >= 2 else ""
            record = {
                "site_id": site_id,
                "name": str(data.get("name") or site_id),
                "site_type": str(data.get("site_type") or default_type or "Generator"),
                "state_code": prefix,
                "registered": False,
                "can_esign": False,
                "limited_esign": False,
                "has_registered_emanifest_user": False,
                "site_state": {"code": prefix, "name": ""},
            }
        for key, value in data.items():
            if key in Handler.model_fields and value is not None:
                record[key] = value
        try:
            return Handler(**record)
        except Exception:
            return base

    def _apply_correction(self, manifest: Manifest, path: str, value) -> bool:
        segments: List[tuple] = []
        for part in str(path).split("."):
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)(?:\[(\d+)\])?$", part.strip())
            if not match:
                return False
            name = _snake(match.group(1))
            index = int(match.group(2)) if match.group(2) is not None else None
            segments.append((name, index))
        if not segments:
            return False
        container = manifest
        for position, (name, index) in enumerate(segments):
            last = position == len(segments) - 1
            if name not in type(container).model_fields:
                return False
            current = getattr(container, name)
            if last and index is None:
                try:
                    setattr(container, name, value)
                    return True
                except Exception:
                    return False
            if index is not None:
                if not isinstance(current, list) or index >= len(current):
                    return False
                if last:
                    try:
                        current[index] = value
                        return True
                    except Exception:
                        return False
                container = current[index]
            else:
                container = current
        return False

    # ------------------------------------------------------------------
    # waste-line parsing
    # ------------------------------------------------------------------
    def _parse_line(self, raw, index: int, taken: set):
        """Parse and validate one waste line; returns (line, errors, warnings)."""
        errors: List[dict] = []
        warnings: List[dict] = []
        if not isinstance(raw, dict):
            return None, [{"code": "MISSING_REQUIRED_ELEMENT", "field": f"wastes[{index}]",
                           "message": "Each waste line shall be an object", "value": str(raw)}], []

        def fail(code: str, field: str, message: str, value="") -> None:
            errors.append({"code": code, "field": field, "message": message, "value": str(value)})

        def warn(code: str, field: str, message: str, value="") -> None:
            warnings.append({"code": code, "field": field, "message": message, "value": str(value)})

        data = self._clean(raw)
        line_number = data.get("line_number")
        if not isinstance(line_number, int) or isinstance(line_number, bool) or line_number < 1:
            fail("MISSING_REQUIRED_ELEMENT", f"wastes[{index}].lineNumber",
                 "lineNumber is required and shall be a positive integer", line_number)
            line_number = index + 1
        if line_number in taken:
            fail("DUPLICATE_LINE_NUMBER", f"wastes[{index}].lineNumber",
                 f"lineNumber {line_number} is already used on this manifest", line_number)
        taken.add(line_number)

        dot_hazardous = bool(data.get("dot_hazardous", False))
        epa_waste = bool(data.get("epa_waste", False))
        br = bool(data.get("br", False))
        pcb = bool(data.get("pcb", False))
        waste_description = str(data.get("waste_description") or "")[:500]

        dot_information = None
        dot_raw = data.get("dot_information")
        if dot_hazardous:
            if not isinstance(dot_raw, dict):
                fail("MISSING_REQUIRED_ELEMENT", f"wastes[{index}].dotInformation",
                     "dotInformation is required when dotHazardous is true", "true")
            else:
                dot_data = self._clean(dot_raw)
                id_raw = self._clean(dot_data.get("id_number"))
                printed = str(dot_data.get("printed_dot_information") or "")
                code = str(id_raw.get("code") or "")
                if not code:
                    fail("MISSING_REQUIRED_ELEMENT", f"wastes[{index}].dotInformation.idNumber.code",
                         "dotInformation.idNumber.code is required when dotHazardous is true")
                if not printed:
                    fail("MISSING_REQUIRED_ELEMENT", f"wastes[{index}].dotInformation.printedDotInformation",
                         "printedDotInformation is required when dotHazardous is true")
                else:
                    printed = printed[:500]
                dot_information = DotInformation(
                    id_number=CodeDescription(code=code, description=self._describe("dot_id_numbers", code)),
                    printed_dot_information=printed,
                )
        elif not waste_description:
            fail("MISSING_REQUIRED_ELEMENT", f"wastes[{index}].wasteDescription",
                 "wasteDescription is required when dotHazardous is false")

        quantity = None
        quantity_raw = data.get("quantity")
        if quantity_raw is not None:
            if not isinstance(quantity_raw, dict):
                fail("MISSING_REQUIRED_ELEMENT", f"wastes[{index}].quantity",
                     "quantity shall be an object", quantity_raw)
            else:
                quantity_data = self._clean(quantity_raw)
                unit_raw = self._clean(quantity_data.get("unit_of_measurement"))
                unit_code = str(unit_raw.get("code") or "")
                container_raw = self._clean(quantity_data.get("container_type"))
                container_code = str(container_raw.get("code") or "")
                if not unit_code:
                    fail("UNKNOWN_UNIT_OF_MEASUREMENT", f"wastes[{index}].quantity.unitOfMeasurement",
                         "unitOfMeasurement is required when quantity is present")
                elif unit_code not in self._codes("quantity_units_of_measurement"):
                    fail("UNKNOWN_UNIT_OF_MEASUREMENT", f"wastes[{index}].quantity.unitOfMeasurement",
                         f"Unit of measurement {unit_code} is not a known quantity unit", unit_code)
                if container_code and container_code not in self._codes("container_type_codes"):
                    fail("UNKNOWN_CONTAINER_TYPE", f"wastes[{index}].quantity.containerType.code",
                         f"Container type {container_code} is not a known container type", container_code)
                try:
                    amount = float(quantity_data.get("quantity") or 0)
                    container_number = int(quantity_data.get("container_number") or 0)
                except (TypeError, ValueError):
                    amount = 0.0
                    container_number = 0
                    fail("MISSING_REQUIRED_ELEMENT", f"wastes[{index}].quantity.quantity",
                         "quantity and containerNumber shall be numeric", quantity_data.get("quantity"))
                quantity = Quantity(
                    container_number=max(0, min(99999, container_number)),
                    container_type=CodeDescription(code=container_code,
                                                   description=self._describe("container_type_codes", container_code)),
                    quantity=max(0.0, min(99999999999.0, amount)),
                    unit_of_measurement=CodeDescription(
                        code=unit_code,
                        description=self._describe("quantity_units_of_measurement", unit_code)),
                )

        waste_raw = data.get("hazardous_waste")
        waste_data = self._clean(waste_raw) if isinstance(waste_raw, dict) else {}

        def parse_codes(key: str, table: str) -> List[CodeDescription]:
            codes: List[CodeDescription] = []
            items = waste_data.get(key) or []
            if not isinstance(items, list):
                return codes
            for position, item in enumerate(items):
                if isinstance(item, dict):
                    code = str(self._clean(item).get("code") or "")
                else:
                    code = str(item)
                if not code:
                    continue
                if code not in self._codes(table):
                    fail("UNKNOWN_WASTE_CODE", f"wastes[{index}].hazardousWaste.{_camel(key)}[{position}].code",
                         f"Waste code {code} is not a known {table.replace('_', ' ')} code", code)
                codes.append(CodeDescription(code=code, description=self._describe(table, code)))
            return codes

        hazardous_waste = HazardousWaste(
            federal_waste_codes=parse_codes("federal_waste_codes", "federal_waste_codes"),
            tsdf_state_waste_codes=parse_codes("tsdf_state_waste_codes", "state_waste_codes"),
            generator_state_waste_codes=parse_codes("generator_state_waste_codes", "state_waste_codes"),
            tx_waste_codes=self._string_list(waste_data.get("tx_waste_codes")),
        )

        management_method = None
        method_raw = data.get("management_method")
        if isinstance(method_raw, dict):
            method_data = self._clean(method_raw)
            method_code = str(method_data.get("code") or "")
            if method_code:
                if method_code not in self._codes("management_method_codes"):
                    fail("UNKNOWN_MANAGEMENT_METHOD", f"wastes[{index}].managementMethod.code",
                         f"Management method {method_code} is not a known management method code", method_code)
                management_method = CodeDescription(code=method_code,
                                                    description=self._describe("management_method_codes", method_code))

        br_info = None
        br_raw = data.get("br_info")
        if br:
            if br_raw is None:
                fail("MISSING_REQUIRED_ELEMENT", f"wastes[{index}].brInfo",
                     "brInfo is required when br is true")
            elif not isinstance(br_raw, dict):
                fail("INVALID_BR_INFO", f"wastes[{index}].brInfo", "brInfo shall be an object", br_raw)
            else:
                br_data = self._clean(br_raw)
                form = self._clean(br_data.get("form_code"))
                source = self._clean(br_data.get("source_code"))
                minimisation = self._clean(br_data.get("waste_minimization_code"))
                density_unit = self._clean(br_data.get("density_unit_of_measurement"))
                try:
                    density = float(br_data.get("density") or 0)
                except (TypeError, ValueError):
                    density = 0.0
                    fail("INVALID_BR_INFO", f"wastes[{index}].brInfo.density", "density shall be numeric",
                         br_data.get("density"))
                br_info = BrInfo(
                    density=max(0.0, min(999.99, density)),
                    density_unit_of_measurement=CodeDescription(code=str(density_unit.get("code") or "")),
                    form_code=CodeDescription(code=str(form.get("code") or ""), description=str(form.get("description") or "")),
                    source_code=CodeDescription(code=str(source.get("code") or ""), description=str(source.get("description") or "")),
                    waste_minimization_code=CodeDescription(code=str(minimisation.get("code") or ""),
                                                            description=str(minimisation.get("description") or "")),
                    mixed_radioactive_waste=bool(br_data.get("mixed_radioactive_waste", False)),
                )
                if not (br_info.form_code.code and br_info.source_code.code and management_method):
                    warn("BR_INFO_INCOMPLETE", f"wastes[{index}].brInfo",
                         f"Waste line {line_number} is flagged for biennial reporting but has no form code, source code or management method")

        pcb_infos: List[PcbInfo] = []
        pcb_raw = data.get("pcb_infos")
        if isinstance(pcb_raw, list):
            for item in pcb_raw:
                if not isinstance(item, dict):
                    continue
                item_data = self._clean(item)
                load = self._clean(item_data.get("load_type"))
                try:
                    weight = float(item_data.get("weight") or 0)
                except (TypeError, ValueError):
                    weight = 0.0
                pcb_infos.append(PcbInfo(
                    load_type=CodeDescription(code=str(load.get("code") or "")),
                    article_container_id=str(item_data.get("article_container_id") or ""),
                    date_of_removal=str(item_data.get("date_of_removal") or ""),
                    weight=max(0.0, weight),
                    waste_type=str(item_data.get("waste_type") or ""),
                    bulk_identity=str(item_data.get("bulk_identity") or ""),
                ))
        if pcb and not pcb_infos:
            warn("PCB_INFO_MISSING", f"wastes[{index}].pcbInfos",
                 "pcbInfos is expected when pcb is true")

        discrepancy_residue_info = None
        discrepancy_raw = data.get("discrepancy_residue_info")
        if isinstance(discrepancy_raw, dict):
            discrepancy_data = self._clean(discrepancy_raw)
            waste_quantity = bool(discrepancy_data.get("waste_quantity", False))
            waste_type = bool(discrepancy_data.get("waste_type", False))
            comments = str(discrepancy_data.get("discrepancy_comments") or "")
            if (waste_quantity or waste_type) and not comments:
                fail("DISCREPANCY_COMMENTS_REQUIRED", f"wastes[{index}].discrepancyResidueInfo.discrepancyComments",
                     "discrepancyComments is required when wasteQuantity or wasteType is true")
            if len(comments) > 255:
                fail("DISCREPANCY_COMMENTS_REQUIRED", f"wastes[{index}].discrepancyResidueInfo.discrepancyComments",
                     "discrepancyComments shall be 255 characters or fewer", len(comments))
            discrepancy_residue_info = DiscrepancyResidueInfo(
                waste_quantity=waste_quantity,
                waste_type=waste_type,
                discrepancy_comments=comments[:255],
                residue=bool(discrepancy_data.get("residue", False)),
                residue_comments=str(discrepancy_data.get("residue_comments") or ""),
            )

        additional_info = None
        additional_raw = data.get("additional_info")
        if isinstance(additional_raw, dict):
            additional_data = self._clean(additional_raw)
            comments: List[Comment] = []
            raw_comments = additional_data.get("comments")
            if isinstance(raw_comments, list):
                for item in raw_comments:
                    if isinstance(item, dict):
                        item_data = self._clean(item)
                        comments.append(Comment(label=str(item_data.get("label") or ""),
                                                description=str(item_data.get("description") or ""),
                                                handler_id=str(item_data.get("handler_id") or "")))
            additional_info = WasteAdditionalInfo(
                consent_number=str(additional_data.get("consent_number") or ""),
                comments=comments,
                handling_instructions=str(additional_data.get("handling_instructions") or ""),
                pcb_alternate_designated_facility=str(additional_data.get("pcb_alternate_designated_facility") or ""),
            )

        line = WasteLine(
            line_number=line_number,
            dot_hazardous=dot_hazardous,
            epa_waste=epa_waste,
            br=br,
            pcb=pcb,
            waste_description=waste_description,
            dot_information=dot_information,
            quantity=quantity,
            hazardous_waste=hazardous_waste,
            management_method=management_method,
            br_info=br_info,
            pcb_infos=pcb_infos,
            discrepancy_residue_info=discrepancy_residue_info,
            additional_info=additional_info,
        )
        return line, errors, warnings

    def _parse_lines(self, lines, existing_numbers) -> tuple:
        """Parse a full list of waste lines, returning (lines, errors, warnings)."""
        parsed: List[WasteLine] = []
        errors: List[dict] = []
        warnings: List[dict] = []
        taken = set(existing_numbers)
        if lines is None:
            return parsed, [{"code": "MISSING_REQUIRED_ELEMENT", "field": "wastes",
                             "message": "at least one waste line is required", "value": ""}], []
        if not isinstance(lines, list):
            return parsed, [{"code": "MISSING_REQUIRED_ELEMENT", "field": "wastes",
                             "message": "wastes shall be an array of waste lines", "value": str(lines)}], []
        for index, raw in enumerate(lines):
            line, line_errors, line_warnings = self._parse_line(raw, index, taken)
            errors.extend(line_errors)
            warnings.extend(line_warnings)
            if line is not None:
                parsed.append(line)
        return parsed, errors, warnings

    # ------------------------------------------------------------------
    # derived deadlines
    # ------------------------------------------------------------------
    def _deadline_rows(self) -> List[Deadline]:
        rows: List[Deadline] = []
        today = self._today()
        windows = self.config.site_profile.policy_windows

        for mtn in sorted(self.config.manifests):
            manifest = self.config.manifests[mtn]
            generator_signatures = [s for s in self._signatures_for(mtn) if s.site_type == "Generator"]
            if generator_signatures and not manifest.signature_status:
                basis = self._to_date(manifest.shipped_date)
                if basis is None:
                    basis = self._to_date(generator_signatures[0].printed_signature_date)
                if basis is not None:
                    report = self._exception_report_for(mtn)
                    contacted = bool(report and report.followup_contacts)
                    submitted = bool(report and report.submitted_date)
                    due = basis + timedelta(days=windows.delivery_followup_window_days)
                    days, status = self._bucket(due, today, contacted)
                    rows.append(Deadline(
                        category="DELIVERY_FOLLOWUP", entity_ref=mtn, manifest_tracking_number=mtn,
                        obligation="Contact the initial transporter and/or the designated facility for the signed return copy",
                        regulation="40 CFR 262.42(a)(1)", basis_date=basis.isoformat(), due_date=due.isoformat(),
                        days_remaining=days, status=status))
                    due = basis + timedelta(days=windows.exception_report_window_days)
                    days, status = self._bucket(due, today, submitted)
                    rows.append(Deadline(
                        category="EXCEPTION_REPORT", entity_ref=mtn, manifest_tracking_number=mtn,
                        obligation="Submit the exception report with a legible manifest copy and an explanation of the efforts taken",
                        regulation="40 CFR 262.42(a)(2)/(b)", basis_date=basis.isoformat(), due_date=due.isoformat(),
                        days_remaining=days, status=status))
            retention = self._retention_due(manifest)
            if retention is not None:
                days, status = self._bucket(retention, today, False)
                rows.append(Deadline(
                    category="RECORD_RETENTION", entity_ref=mtn, manifest_tracking_number=mtn,
                    obligation="Retain the signed manifest and its records",
                    regulation="40 CFR 262.40", basis_date=manifest.certified_date[:10],
                    due_date=retention.isoformat(), days_remaining=days, status=status))

        for report_id in sorted(self.config.discrepancy_reports):
            report = self.config.discrepancy_reports[report_id]
            basis = self._to_date(report.discovered_date)
            if basis is None:
                continue
            due = basis + timedelta(days=windows.discrepancy_window_days)
            reported = bool(report.submitted_date)
            resolved = bool(report.resolved)
            days, status = self._bucket(due, today, reported or resolved)
            rows.append(Deadline(
                category="DISCREPANCY_REPORT", entity_ref=report_id,
                manifest_tracking_number=report.manifest_tracking_number,
                obligation="File the discrepancy report through e-Manifest",
                regulation="40 CFR 264.72(d)", basis_date=basis.isoformat(), due_date=due.isoformat(),
                days_remaining=days, status=status))
            days, status = self._bucket(due, today, resolved)
            rows.append(Deadline(
                category="DISCREPANCY_RESOLUTION", entity_ref=report_id,
                manifest_tracking_number=report.manifest_tracking_number,
                obligation="Resolve the significant discrepancy with the generator or transporter",
                regulation="40 CFR 264.72(d)", basis_date=basis.isoformat(), due_date=due.isoformat(),
                days_remaining=days, status=status))

        for request_id in sorted(self.config.correction_requests):
            request = self.config.correction_requests[request_id]
            if request.correction_request_status == "Cancelled":
                continue
            basis = self._to_date(request.correction_request_date)
            if basis is None:
                continue
            due = basis + timedelta(days=windows.state_correction_response_days)
            met = request.correction_request_status == "IndustryResponded"
            days, status = self._bucket(due, today, met)
            rows.append(Deadline(
                category="CORRECTION_RESPONSE", entity_ref=request_id,
                manifest_tracking_number=request.manifest_tracking_number,
                obligation="Answer the state agency's correction request",
                regulation="40 CFR 264.71 / state program", basis_date=basis.isoformat(),
                due_date=due.isoformat(), days_remaining=days, status=status))

        for year in self._biennial_years():
            basis = date(year, 12, 31)
            due = date(year + 1, 3, 1)
            submitted = any(
                report.reporting_year == year and report.submitted_date
                for report in self.config.biennial_reports.values()
            )
            days, status = self._bucket(due, today, submitted)
            rows.append(Deadline(
                category="BIENNIAL_REPORT", entity_ref=f"BR-{year}",
                obligation=f"Submit EPA Form 8700-13 A/B for reporting year {year}",
                regulation="40 CFR 262.41(a)", basis_date=basis.isoformat(), due_date=due.isoformat(),
                days_remaining=days, status=status))

        rows.sort(key=lambda r: (r.due_date, r.category, r.entity_ref, r.regulation))
        for position, row in enumerate(rows, start=1):
            row.deadline_id = f"DL-{position:04d}"
        return rows

    def _biennial_years(self) -> List[int]:
        years = set()
        for manifest in self.config.manifests.values():
            if not any(line.br for line in manifest.wastes):
                continue
            basis = (self._to_date(manifest.shipped_date)
                     or self._to_date(manifest.certified_date)
                     or self._to_date(manifest.created_date))
            if basis is not None:
                years.add(basis.year)
        for report in self.config.biennial_reports.values():
            if report.submitted_date:
                years.add(report.reporting_year)
        return sorted(years)

    def _open_deadlines(self, mtn: str) -> List[Deadline]:
        return [row for row in self._deadline_rows()
                if row.manifest_tracking_number == mtn and row.status != "MET"]

    def _next_due(self, mtn: str) -> str:
        rows = sorted(row.due_date for row in self._open_deadlines(mtn))
        return rows[0] if rows else ""

    # ------------------------------------------------------------------
    # 1. get_site_profile
    # ------------------------------------------------------------------
    @tool
    def get_site_profile(self) -> dict:
        """Return the operating site's identity, e-signature capability, policy windows and today.

        Returns:
            The SiteProfile record with policy_windows and today.
        """
        return self.config.site_profile.model_dump()

    # ------------------------------------------------------------------
    # 2. get_reference_data
    # ------------------------------------------------------------------
    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None, limit: int = 50) -> dict:
        """Look up every controlled code list used to validate manifests.

        Args:
            table: name of the code table to return; None returns all tables.
            query: case-insensitive substring matched against code and description.
            limit: maximum rows returned per table.

        Returns:
            A dictionary of tables with their rows, or UNKNOWN_TABLE.
        """
        tables = self.config.reference_tables
        if table is not None:
            if table not in tables:
                return {"error": "UNKNOWN_TABLE", "message": f"No reference table named '{table}'"}
            names = [table]
        else:
            names = sorted(tables.keys())
        try:
            size = max(0, int(limit))
        except (TypeError, ValueError):
            size = 50
        output: Dict[str, List[dict]] = {}
        for name in names:
            rows = tables[name]
            if query:
                needle = str(query).lower()
                rows = [row for row in rows
                        if needle in row.code.lower() or needle in row.description.lower()]
            output[name] = [row.model_dump() for row in rows[:size]]
        return {"tables": output}

    # ------------------------------------------------------------------
    # 3. search_handlers
    # ------------------------------------------------------------------
    @tool
    def search_handlers(self, state_code: Optional[str] = None, site_type: Optional[str] = None,
                        query: Optional[str] = None) -> dict:
        """Discover the EPA site IDs of generators, transporters, TSDFs and brokers by state and type.

        Args:
            state_code: two-character state code keying the lookup.
            site_type: Generator | Transporter | Tsdf | Broker.
            query: optional handler-name substring filter.

        Returns:
            A flat EPA-ID array plus the matching handler rows.
        """
        if not isinstance(state_code, str) or len(state_code.strip()) != 2 or not state_code.strip().isalpha():
            return {"error": "INVALID_STATE_CODE",
                    "message": "State code must be a two-character alphabetic code"}
        if site_type not in self._codes("site_types"):
            return {"error": "INVALID_SITE_TYPE",
                    "message": "Site type must be one of Generator, Transporter, Tsdf, Broker"}
        wanted_state = state_code.strip().upper()
        needle = str(query).lower() if query else None
        rows = []
        for site_id in sorted(self.config.handlers):
            handler = self.config.handlers[site_id]
            if handler.site_type != site_type:
                continue
            if handler.state_code.upper() != wanted_state:
                continue
            if needle and needle not in handler.name.lower() and needle not in handler.site_id.lower():
                continue
            rows.append(handler.model_dump())
        return {"epa_site_ids": [row["site_id"] for row in rows], "handlers": rows}

    # ------------------------------------------------------------------
    # 4. list_manifests
    # ------------------------------------------------------------------
    @tool
    def list_manifests(self, status: Optional[str] = None, submission_type: Optional[str] = None,
                       site_id: Optional[str] = None, site_type: Optional[str] = None,
                       transporter_order: Optional[int] = None, date_type: Optional[str] = None,
                       start_date: Optional[str] = None, end_date: Optional[str] = None,
                       correction_request_status: Optional[str] = None, due_before: Optional[str] = None,
                       overdue_only: bool = False, limit: int = 20, cursor: Optional[str] = None) -> dict:
        """List the manifest inventory, including each manifest's next due date and open obligations.

        Args:
            status: manifest status filter.
            submission_type: FullElectronic | DataImage5Copy | Hybrid | Image.
            site_id: restrict to manifests where this EPA ID is a party.
            site_type: party role of site_id.
            transporter_order: restrict to manifests where the party is the transporter at this order.
            date_type: CertifiedDate | ReceivedDate | ShippedDate | UpdatedDate | QuickSignDate.
            start_date: inclusive lower bound for the date window.
            end_date: inclusive upper bound for the date window.
            correction_request_status: NotSent | Sent | IndustryResponded | Cancelled.
            due_before: only manifests with an obligation due on or before this date.
            overdue_only: restrict to manifests with at least one overdue obligation.
            limit: page size.
            cursor: opaque pagination cursor from a previous result.

        Returns:
            A page of inventory rows with the pagination cursor and the total count.
        """
        rows = []
        for mtn in sorted(self.config.manifests):
            manifest = self.config.manifests[mtn]
            if status is not None and manifest.status != status:
                continue
            if submission_type is not None and manifest.submission_type != submission_type:
                continue
            if site_id is not None:
                if site_type == "Generator" and (manifest.generator is None or manifest.generator.site_id != site_id):
                    continue
                if site_type == "Tsdf" and (manifest.designated_facility is None or manifest.designated_facility.site_id != site_id):
                    continue
                if site_type == "Broker" and (manifest.broker is None or manifest.broker.site_id != site_id):
                    continue
                if site_type == "Transporter" and not any(t.site_id == site_id for t in manifest.transporters):
                    continue
                if site_type is None:
                    parties = [manifest.generator, manifest.designated_facility, manifest.broker] + list(manifest.transporters)
                    if not any(party is not None and party.site_id == site_id for party in parties):
                        continue
            if transporter_order is not None:
                if not any(t.order == transporter_order for t in manifest.transporters):
                    continue
                if site_id is not None and not any(
                        t.order == transporter_order and t.site_id == site_id for t in manifest.transporters):
                    continue
            if correction_request_status is not None:
                matched = False
                for request_id in manifest.correction_requests:
                    request = self.config.correction_requests.get(request_id)
                    if request is not None and request.correction_request_status == correction_request_status:
                        matched = True
                if not matched:
                    continue
            if date_type is not None:
                lookups = {
                    "CertifiedDate": manifest.certified_date,
                    "ReceivedDate": manifest.received_date,
                    "ShippedDate": manifest.shipped_date,
                    "UpdatedDate": manifest.updated_date,
                    "QuickSignDate": manifest.updated_date,
                }
                value = self._to_date(lookups.get(date_type, ""))
                if value is None:
                    continue
                lower = self._to_date(start_date) if start_date else None
                upper = self._to_date(end_date) if end_date else None
                if lower is not None and value < lower:
                    continue
                if upper is not None and value > upper:
                    continue
            obligations = self._open_deadlines(mtn)
            if overdue_only and not any(row.status == "OVERDUE" for row in obligations):
                continue
            if due_before is not None:
                bound = self._to_date(due_before)
                if bound is None or not any(self._to_date(row.due_date) is not None
                                            and self._to_date(row.due_date) <= bound for row in obligations):
                    continue
            rows.append({
                "manifest_tracking_number": mtn,
                "status": manifest.status,
                "submission_type": manifest.submission_type,
                "shipped_date": manifest.shipped_date[:10],
                "signature_status": manifest.signature_status,
                "discrepancy": manifest.discrepancy,
                "rejection": manifest.rejection,
                "locked": manifest.locked,
                "lock_reason": manifest.lock_reason,
                "next_due": self._next_due(mtn),
                "open_obligation_count": len(obligations),
            })

        offset = 0
        if cursor:
            try:
                offset = max(0, int(cursor))
            except (TypeError, ValueError):
                offset = 0
        try:
            page_size = max(1, int(limit))
        except (TypeError, ValueError):
            page_size = 20
        page = rows[offset:offset + page_size]
        next_cursor = str(offset + page_size) if offset + page_size < len(rows) else None
        return {"manifests": page, "cursor": next_cursor, "total": len(rows)}

    # ------------------------------------------------------------------
    # 5. get_manifest
    # ------------------------------------------------------------------
    @tool
    def get_manifest(self, manifest_tracking_number: Optional[str] = None,
                     include_attachments: bool = False) -> dict:
        """Read one complete manifest aggregate.

        Args:
            manifest_tracking_number: MTN of the manifest to read.
            include_attachments: include printed_document and form_document metadata.

        Returns:
            The full manifest object, or MANIFEST_NOT_FOUND / INVALID_MTN_FORMAT.
        """
        mtn = str(manifest_tracking_number or "").strip()
        if not MTN_PATTERN.match(mtn):
            return {"error": "INVALID_MTN_FORMAT",
                    "message": "Manifest tracking number must match [0-9]{9}[A-Z]{3}",
                    "manifest_tracking_number": mtn}
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        data = manifest.model_dump()
        data["is_public"] = self._is_public(manifest)
        data["signatures"] = [s.model_dump() for s in self._signatures_for(mtn)]
        data["correction_requests"] = [
            self.config.correction_requests[request_id].model_dump()
            for request_id in manifest.correction_requests
            if request_id in self.config.correction_requests
        ]
        if not include_attachments:
            data.pop("printed_document", None)
            data.pop("form_document", None)
        return data

    # ------------------------------------------------------------------
    # 6. create_manifest
    # ------------------------------------------------------------------
    @tool
    def create_manifest(self, submission_type: str = "FullElectronic", manifest_tracking_number: Optional[str] = None,
                        status: str = "Pending", generator: Optional[dict] = None,
                        transporters: Optional[List[dict]] = None, designated_facility: Optional[dict] = None,
                        broker: Optional[dict] = None, wastes: Optional[List[dict]] = None,
                        shipped_date: Optional[str] = None, additional_info: Optional[dict] = None,
                        is_import: Optional[bool] = None, import_info: Optional[dict] = None,
                        is_export: Optional[bool] = None, export_info: Optional[dict] = None,
                        contains_previous_reject_or_residue: bool = False,
                        printed_document: Optional[dict] = None) -> dict:
        """Open a shipment and obtain its Manifest Tracking Number.

        Args:
            submission_type: FullElectronic | DataImage5Copy | Hybrid | Image.
            manifest_tracking_number: caller-supplied MTN; required for DataImage5Copy/Image.
            status: initial status; Pending or Scheduled for FullElectronic/Hybrid.
            generator: Handler-shaped generator, defaulting to the operating site.
            transporters: ordered Handler-shaped transporters, each with order.
            designated_facility: Handler-shaped receiving TSDF.
            broker: optional Handler-shaped broker.
            wastes: WasteLine objects to create with the manifest.
            shipped_date: date the waste was accepted by the initial transporter.
            additional_info: additional_info block.
            is_import: flag whether the shipment is an import.
            import_info: import generator and port of entry details.
            is_export: flag whether the shipment is an export.
            export_info: exporter, export TSDF and port of exit details.
            contains_previous_reject_or_residue: true when this manifest ships rejected waste or residue.
            printed_document: scanned form metadata, required for DataImage5Copy/Image.

        Returns:
            The crud envelope with the assigned MTN, or a refusal.
        """
        report_id = self._report_id()
        if submission_type not in self._codes("submission_types"):
            return {"error": "MISSING_REQUIRED_ELEMENT",
                    "message": "submissionType must be one of FullElectronic, DataImage5Copy, Hybrid, Image",
                    "reportId": report_id}
        generated = submission_type in ("FullElectronic", "Hybrid")
        supplied = str(manifest_tracking_number or "").strip()
        printed = self._clean(printed_document)

        if generated:
            if supplied:
                return {"error": "MTN_REQUIRED_FOR_SUBMISSION_TYPE",
                        "message": f"manifestTrackingNumber must be omitted for {submission_type}; the service generates it",
                        "reportId": report_id}
            if status not in ("Pending", "Scheduled"):
                return {"error": "INVALID_INITIAL_STATUS",
                        "message": f"{submission_type} accepts an initial status of Pending or Scheduled",
                        "reportId": report_id}
        else:
            if not MTN_PATTERN.match(supplied):
                return {"error": "MTN_REQUIRED_FOR_SUBMISSION_TYPE",
                        "message": f"manifestTrackingNumber matching [0-9]{{9}}[A-Z]{{3}} is required for {submission_type}",
                        "reportId": report_id}
            if supplied in self.config.manifests:
                return {"error": "MTN_ALREADY_EXISTS", "message": f"Manifest {supplied} already exists",
                        "reportId": report_id}
            if not printed:
                return {"error": "MISSING_REQUIRED_ELEMENT",
                        "message": f"printedDocument is required for {submission_type}",
                        "reportId": report_id}
            if status not in ("ReadyForSignature", "Pending", ""):
                return {"error": "INVALID_INITIAL_STATUS",
                        "message": f"{submission_type} is assigned the initial status ReadyForSignature",
                        "reportId": report_id}
            status = "ReadyForSignature"

        operator = self.config.handlers.get(self.config.site_profile.site_id)
        if operator is None:
            operator = self._handler_from_raw({"site_id": self.config.site_profile.site_id},
                                              default_type="Generator")
        generator_party = self._handler_from_raw(generator, "Generator") if generator else operator
        if generator_party is None:
            generator_party = operator

        errors: List[dict] = []
        warnings: List[dict] = []
        if generator is not None and self._handler_from_raw(generator, "Generator") is None:
            errors.append({"field": "generator.siteId", "message": "generator.siteId is required", "value": ""})
        facility = None
        if designated_facility is None:
            errors.append({"field": "designatedFacility.siteId",
                           "message": "designatedFacility is required to save a manifest", "value": ""})
        else:
            facility = self._handler_from_raw(designated_facility, "Tsdf")
            if facility is None:
                errors.append({"field": "designatedFacility.siteId",
                               "message": "designatedFacility.siteId is required", "value": ""})

        transporter_parties: List[Handler] = []
        used_orders = set()
        if transporters is not None:
            if not isinstance(transporters, list):
                errors.append({"field": "transporters", "message": "transporters shall be an array", "value": ""})
            else:
                for position, raw in enumerate(transporters):
                    party = self._handler_from_raw(raw, "Transporter")
                    order_data = self._clean(raw)
                    order = order_data.get("order")
                    if party is None:
                        errors.append({"field": f"transporters[{position}].siteId",
                                       "message": "transporters[].siteId is required", "value": ""})
                        continue
                    if not isinstance(order, int) or isinstance(order, bool) or order < 1:
                        errors.append({"field": f"transporters[{position}].order",
                                       "message": "each transporter requires a positive order", "value": str(order)})
                        continue
                    if order in used_orders:
                        errors.append({"field": f"transporters[{position}].order",
                                       "message": f"transporter order {order} is duplicated", "value": str(order)})
                        continue
                    used_orders.add(order)
                    transporter_parties.append(party.model_copy(update={"order": order}))

        parsed_lines: List[WasteLine] = []
        if wastes is not None:
            parsed_lines, line_errors, line_warnings = self._parse_lines(wastes, [])
            errors.extend(line_errors)
            warnings.extend(line_warnings)

        if errors:
            return {
                "reportId": report_id,
                "manifestTrackingNumber": supplied or None,
                "operationStatus": "Failed",
                "date": self._now(),
                "errors": errors,
                "warnings": warnings,
                "generatorReport": {
                    "entityId": {"entityIdField": "siteId", "entityIdValue": generator_party.site_id if generator_party else ""},
                    "errors": [e for e in errors if "generator" in str(e.get("field", ""))],
                    "warnings": [],
                },
                "transportersReports": [
                    {"entityId": {"entityIdField": "siteId", "entityIdValue": party.site_id},
                     "errors": [], "warnings": []}
                    for party in transporter_parties
                ],
                "tsdfReport": {
                    "entityId": {"entityIdField": "siteId", "entityIdValue": facility.site_id if facility else ""},
                    "errors": [e for e in errors if "designatedFacility" in str(e.get("field", ""))],
                    "warnings": [],
                },
                "wastesReports": [
                    {"entityId": {"entityIdField": "lineNumber", "entityIdValue": str(position + 1)},
                     "errors": [e for e in errors if str(e.get("field", "")).startswith(f"wastes[{position}]")],
                     "warnings": [w for w in warnings if str(w.get("field", "")).startswith(f"wastes[{position}]")]}
                    for position in range(len(wastes) if isinstance(wastes, list) else 0)
                ],
            }

        mtn = supplied if supplied else self._generate_mtn()
        report_id = self._commit_report_id()
        additional = self._clean(additional_info)
        comments: List[Comment] = []
        raw_comments = additional.get("comments")
        if isinstance(raw_comments, list):
            for item in raw_comments:
                if isinstance(item, dict):
                    item_data = self._clean(item)
                    comments.append(Comment(label=str(item_data.get("label") or ""),
                                            description=str(item_data.get("description") or ""),
                                            handler_id=str(item_data.get("handler_id") or "")))
        broker_party = self._handler_from_raw(broker, "Broker") if broker else None
        import_detail = None
        if isinstance(import_info, dict):
            info = self._clean(import_info)
            gen_raw = self._clean(info.get("import_generator"))
            address_raw = self._clean(gen_raw.get("address"))
            port_raw = self._clean(info.get("port_of_entry"))
            state_raw = self._clean(port_raw.get("state"))
            import_detail = ImportInfo(
                import_generator=ImportGenerator(
                    name=str(gen_raw.get("name") or ""),
                    foreign_id=str(gen_raw.get("foreign_id") or ""),
                    address=Address(
                        address1=str(address_raw.get("address1") or ""),
                        city=str(address_raw.get("city") or ""),
                        state=StateCode(code=str(state_raw.get("code") or ""), name=str(state_raw.get("name") or "")),
                        zip=str(address_raw.get("zip") or ""),
                    ),
                ),
                port_of_entry=PortOfEntry(
                    state=StateCode(code=str(state_raw.get("code") or ""), name=str(state_raw.get("name") or "")),
                    city_port=str(port_raw.get("city_port") or ""),
                ),
            )
        export_detail = None
        if isinstance(export_info, dict):
            info = self._clean(export_info)
            port_raw = self._clean(info.get("port_of_exit"))
            state_raw = self._clean(port_raw.get("state"))
            export_detail = ExportInfo(
                exporter=self._handler_from_raw(info.get("exporter"), "Broker"),
                export_tsdf=self._handler_from_raw(info.get("export_tsdf"), "Tsdf"),
                port_of_exit=PortOfEntry(
                    state=StateCode(code=str(state_raw.get("code") or ""), name=str(state_raw.get("name") or "")),
                    city_port=str(port_raw.get("city_port") or ""),
                ),
            )

        manifest = Manifest(
            manifest_tracking_number=mtn,
            status=status,
            submission_type=submission_type,
            origin_type="Service",
            generator=generator_party,
            designated_facility=facility,
            broker=broker_party,
            transporters=sorted(transporter_parties, key=lambda t: t.order),
            wastes=parsed_lines,
            shipped_date=self._canon_time(shipped_date) if shipped_date else "",
            rejection=False,
            residue=any(line.discrepancy_residue_info is not None and line.discrepancy_residue_info.residue
                        for line in parsed_lines),
            discrepancy=any(line.discrepancy_residue_info is not None
                            and (line.discrepancy_residue_info.waste_quantity or line.discrepancy_residue_info.waste_type)
                            for line in parsed_lines),
            contains_previous_reject_or_residue=bool(contains_previous_reject_or_residue),
            is_import=bool(is_import),
            is_export=bool(is_export),
            import_info=import_detail,
            export_info=export_detail,
            additional_info=AdditionalInfo(
                original_manifest_tracking_numbers=self._string_list(additional.get("original_manifest_tracking_numbers")),
                new_manifest_destination=str(additional.get("new_manifest_destination") or ""),
                comments=comments,
                handling_instructions=str(additional.get("handling_instructions") or ""),
            ),
            printed_document=self._document_info(printed) if printed else None,
            mtn_validation_info=MtnValidationInfo(
                mtn_extraction_status="Completed" if not generated else "NotStarted",
                mtns_match=not generated,
                pdf_mtn=mtn if not generated else "",
                pdf_mtn_unique=not generated,
                mtn_correct=not generated,
            ) if not generated else MtnValidationInfo(),
            created_date=self._now(),
            updated_date=self._now(),
        )
        self.config.manifests[mtn] = manifest
        return {
            "reportId": report_id,
            "manifestTrackingNumber": mtn,
            "operationStatus": "Saved",
            "date": self._now(),
            "errors": [],
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # 7. update_manifest
    # ------------------------------------------------------------------
    @tool
    def update_manifest(self, manifest_tracking_number: Optional[str] = None, status: Optional[str] = None,
                        shipped_date: Optional[str] = None, transporters: Optional[List[dict]] = None,
                        designated_facility: Optional[dict] = None, wastes: Optional[List[dict]] = None,
                        additional_info: Optional[dict] = None) -> dict:
        """Maintain the parties and dates of an unsent manifest and advance Pending to Scheduled.

        Args:
            manifest_tracking_number: MTN of the manifest to update.
            status: the new status; only Pending to Scheduled is accepted.
            shipped_date: revised acceptance date by the initial transporter.
            transporters: replacement ordered transporter array.
            designated_facility: replacement receiving TSDF.
            wastes: replacement waste-line array.
            additional_info: replacement additional_info block.

        Returns:
            The crud envelope, or a refusal that leaves the manifest unchanged.
        """
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        if manifest.locked:
            return {"error": "MANIFEST_LOCKED", "lock_reason": manifest.lock_reason,
                    "message": "Manifest is locked and cannot be updated"}
        if status is not None and status != manifest.status:
            if not (manifest.status == "Pending" and status == "Scheduled"):
                return {"error": "INVALID_STATUS_TRANSITION",
                        "message": f"Status may only move from Pending to Scheduled, not {manifest.status} to {status}"}
        elif manifest.status not in ("Pending", "Scheduled"):
            return {"error": "INVALID_STATUS_TRANSITION",
                    "message": f"Manifest in status {manifest.status} cannot be updated"}
        if wastes is not None:
            refusal = self._edit_refusal(manifest)
            if refusal is not None:
                return refusal

        new_transporters = None
        if transporters is not None:
            if not isinstance(transporters, list):
                return {"error": "MISSING_REQUIRED_ELEMENT", "message": "transporters shall be an array"}
            collected: List[Handler] = []
            orders = set()
            for position, raw in enumerate(transporters):
                party = self._handler_from_raw(raw, "Transporter")
                order = self._clean(raw).get("order")
                if party is None or not isinstance(order, int) or isinstance(order, bool) or order < 1:
                    return {"error": "MISSING_REQUIRED_ELEMENT",
                            "message": f"transporters[{position}] requires a siteId and a positive order"}
                if order in orders:
                    return {"error": "MISSING_REQUIRED_ELEMENT",
                            "message": f"transporter order {order} is duplicated"}
                orders.add(order)
                collected.append(party.model_copy(update={"order": order}))
            new_transporters = sorted(collected, key=lambda t: t.order)

        new_wastes = None
        if wastes is not None:
            parsed, line_errors, _ = self._parse_lines(wastes, [])
            if line_errors:
                return {"error": line_errors[0]["code"], "message": line_errors[0]["message"],
                        "field": line_errors[0]["field"]}
            new_wastes = parsed

        new_facility = None
        if designated_facility is not None:
            new_facility = self._handler_from_raw(designated_facility, "Tsdf")
            if new_facility is None:
                return {"error": "MISSING_REQUIRED_ELEMENT",
                        "message": "designatedFacility.siteId is required"}

        report_id = self._commit_report_id()
        if new_transporters is not None:
            manifest.transporters = new_transporters
        if new_facility is not None:
            manifest.designated_facility = new_facility
        if new_wastes is not None:
            manifest.wastes = new_wastes
            manifest.residue = any(line.discrepancy_residue_info is not None and line.discrepancy_residue_info.residue
                                   for line in new_wastes)
            manifest.discrepancy = any(line.discrepancy_residue_info is not None
                                       and (line.discrepancy_residue_info.waste_quantity
                                            or line.discrepancy_residue_info.waste_type)
                                       for line in new_wastes)
        if shipped_date is not None:
            manifest.shipped_date = self._canon_time(shipped_date)
        if additional_info is not None:
            extra = self._clean(additional_info)
            comments: List[Comment] = []
            raw_comments = extra.get("comments")
            if isinstance(raw_comments, list):
                for item in raw_comments:
                    if isinstance(item, dict):
                        item_data = self._clean(item)
                        comments.append(Comment(label=str(item_data.get("label") or ""),
                                                description=str(item_data.get("description") or ""),
                                                handler_id=str(item_data.get("handler_id") or "")))
            manifest.additional_info = AdditionalInfo(
                original_manifest_tracking_numbers=self._string_list(extra.get("original_manifest_tracking_numbers")),
                new_manifest_destination=str(extra.get("new_manifest_destination") or ""),
                comments=comments,
                handling_instructions=str(extra.get("handling_instructions") or ""),
            )
        if status is not None and status != manifest.status:
            manifest.status = status
        manifest.updated_date = self._now()
        return {
            "reportId": report_id,
            "manifestTrackingNumber": mtn,
            "operationStatus": "Updated",
            "date": self._now(),
            "errors": [],
            "warnings": [],
        }

    # ------------------------------------------------------------------
    # 8. delete_manifest_draft
    # ------------------------------------------------------------------
    @tool
    def delete_manifest_draft(self, manifest_tracking_number: Optional[str] = None) -> dict:
        """Delete an unsent draft manifest created in error.

        Args:
            manifest_tracking_number: MTN of the draft manifest to delete.

        Returns:
            The crud envelope with operationStatus Deleted, or a refusal.
        """
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        if manifest.locked:
            return {"error": "MANIFEST_LOCKED", "lock_reason": manifest.lock_reason,
                    "message": "Manifest is locked and cannot be deleted"}
        if manifest.status not in ("NotAssigned", "Pending"):
            return {"error": "DELETE_NOT_ALLOWED",
                    "message": "Manifest can only be deleted while NotAssigned or Pending"}
        report_id = self._commit_report_id()
        del self.config.manifests[mtn]
        return {
            "reportId": report_id,
            "manifestTrackingNumber": mtn,
            "operationStatus": "Deleted",
            "date": self._now(),
            "errors": [],
            "warnings": [],
        }

    # ------------------------------------------------------------------
    # 9. set_waste_lines
    # ------------------------------------------------------------------
    @tool
    def set_waste_lines(self, manifest_tracking_number: Optional[str] = None, lines: Optional[List[dict]] = None,
                        mode: str = "replace") -> dict:
        """Write the waste streams onto a manifest, validating every code against reference data.

        Only a manifest that has not entered the chain of custody may be rewritten; a signed or
        certified manifest must be changed through the state correction workflow.

        Args:
            manifest_tracking_number: MTN of the manifest whose waste lines are being written.
            lines: WasteLine objects to write.
            mode: replace the whole array or append to it.

        Returns:
            The crud envelope with the written waste lines, or a refusal.
        """
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        if manifest.locked:
            return {"error": "MANIFEST_LOCKED", "lock_reason": manifest.lock_reason,
                    "message": "Manifest is locked and cannot be updated"}
        refusal = self._edit_refusal(manifest)
        if refusal is not None:
            return refusal
        if mode not in ("replace", "append"):
            return {"error": "MISSING_REQUIRED_ELEMENT", "message": "mode must be replace or append"}
        existing = [] if mode == "replace" else [line.line_number for line in manifest.wastes]
        parsed, errors, warnings = self._parse_lines(lines, existing)
        if errors:
            first = errors[0]
            return {"error": first["code"], "message": first["message"], "field": first["field"],
                    "errors": errors}
        report_id = self._commit_report_id()
        combined = parsed if mode == "replace" else list(manifest.wastes) + parsed
        manifest.wastes = combined
        manifest.residue = any(line.discrepancy_residue_info is not None and line.discrepancy_residue_info.residue
                               for line in combined)
        if any(line.discrepancy_residue_info is not None
               and (line.discrepancy_residue_info.waste_quantity or line.discrepancy_residue_info.waste_type)
               for line in combined):
            manifest.discrepancy = True
        manifest.updated_date = self._now()
        return {
            "reportId": report_id,
            "manifestTrackingNumber": mtn,
            "operationStatus": "Updated",
            "date": self._now(),
            "wastes": [_camel_dict(line.model_dump()) for line in manifest.wastes],
            "errors": [],
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # 10. sign_manifest
    # ------------------------------------------------------------------
    def _expected_signer(self, manifest: Manifest) -> Optional[tuple]:
        signatures = self._signatures_for(manifest.manifest_tracking_number)
        if not any(s.site_type == "Generator" for s in signatures):
            return ("Generator", 0)
        for transporter in sorted(manifest.transporters, key=lambda t: t.order):
            if not any(s.site_type == "Transporter" and s.transporter_order == transporter.order
                       for s in signatures):
                return ("Transporter", transporter.order)
        if not manifest.signature_status:
            return ("Tsdf", 0)
        return None

    def _record_version(self, manifest: Manifest, signature: Signature) -> None:
        existing = sorted(
            [v for v in self.config.manifest_versions.values()
             if v.manifest_tracking_number == manifest.manifest_tracking_number
             and v.version_status == "Signed"],
            key=lambda v: v.version_id,
        )
        if existing:
            version = existing[0]
            version.updated_date = self._now()
            version.updated_by = signature.signer.user_id or signature.site_id
            version.epa_site_id = signature.site_id
            version.electronic_signature = ElectronicSignature(
                signer=signature.signer,
                signature_date=signature.electronic_signature_date,
                human_readable_document=signature.human_readable_document,
            )
            return
        version = ManifestVersion(
            version_id=self._next_id("manifest_version", "MV-", 4),
            manifest_tracking_number=manifest.manifest_tracking_number,
            version_number=1,
            version_status="Signed",
            active=True,
            ppc_status="DataQaCompleted",
            electronic_signature=ElectronicSignature(
                signer=signature.signer,
                signature_date=signature.electronic_signature_date,
                human_readable_document=signature.human_readable_document,
            ),
            epa_site_id=signature.site_id,
            created_date=self._now(),
            updated_date=self._now(),
            updated_by=signature.signer.user_id or signature.site_id,
        )
        self.config.manifest_versions[version.version_id] = version

    @tool
    def sign_manifest(self, site_id: Optional[str] = None, site_type: Optional[str] = None,
                      transporter_order: Optional[int] = None, printed_signature_name: Optional[str] = None,
                      printed_signature_date: Optional[str] = None,
                      manifest_tracking_numbers: Optional[List[str]] = None,
                      signature_method: str = "QuickerSign") -> dict:
        """Take one party's chain-of-custody signature on one or more manifests.

        Args:
            site_id: EPA site ID of the signing handler.
            site_type: Generator | Transporter | Tsdf | RejectionInfo_AlternateTsdf.
            transporter_order: the transporter's order; required only for Transporters.
            printed_signature_name: name printed on the signature line; truncated to 80 characters.
            printed_signature_date: date printed on the signature line; normalised to noon UTC.
            manifest_tracking_numbers: MTNs to sign in this call.
            signature_method: QuickerSign | QuickSign.

        Returns:
            The sign envelope with the signer and site reports, or a refusal.
        """
        report_id = self._report_id()
        if site_type not in ("Generator", "Transporter", "Tsdf", "RejectionInfo_AlternateTsdf"):
            return {"error": "INVALID_SITE_TYPE", "reportId": report_id,
                    "message": "siteType must be one of Generator, Transporter, Tsdf, RejectionInfo_AlternateTsdf"}
        if signature_method not in self._codes("signature_methods"):
            return {"error": "INVALID_SITE_TYPE", "reportId": report_id,
                    "message": "signatureMethod must be QuickerSign or QuickSign"}
        site_id = str(site_id or "").strip()
        if not site_id:
            return {"error": "INVALID_SITE_TYPE", "reportId": report_id,
                    "message": "siteId is required"}
        if site_type == "Transporter" and (transporter_order is None
                                           or not isinstance(transporter_order, int)
                                           or isinstance(transporter_order, bool)
                                           or transporter_order < 1):
            return {"error": "TRANSPORTER_ORDER_REQUIRED", "reportId": report_id,
                    "message": "Transporter Order is required when site type is Transporter"}
        if not printed_signature_name or not str(printed_signature_name).strip():
            return {"error": "MISSING_REQUIRED_ELEMENT", "reportId": report_id,
                    "message": "printedSignatureName is required"}
        parsed_day = self._to_date(printed_signature_date)
        if parsed_day is None:
            return {"error": "INVALID_DATE_FORMAT", "reportId": report_id,
                    "message": "printedSignatureDate must be an ISO-8601 date or timestamp",
                    "value": str(printed_signature_date)}
        if not isinstance(manifest_tracking_numbers, list) or not manifest_tracking_numbers:
            return {"error": "MANIFEST_NOT_READY_FOR_SIGNATURE", "reportId": report_id,
                    "message": "manifestTrackingNumbers must name at least one manifest"}

        warnings = []
        printed_name = str(printed_signature_name).strip()
        if len(printed_name) > 80:
            warnings.append({
                "field": "printedSignatureName",
                "message": "Printed Signature Name is truncated to 80 characters",
                "value": printed_name,
            })
            printed_name = printed_name[:80]
        if str(printed_signature_date).strip() != f"{parsed_day.isoformat()}T12:00:00.000+0000":
            warnings.append({
                "field": "printedSignatureDate",
                "message": "Printed Signature Date is set to noon UTC of the day of the provided date",
                "value": str(printed_signature_date),
            })
        noon = f"{parsed_day.isoformat()}T12:00:00.000+0000"

        signer = None
        handler = self.config.handlers.get(site_id)
        if handler is not None and handler.contact is not None:
            signer = Signer(
                user_id=f"{handler.contact.first_name}{handler.contact.last_name}RCRA".upper() or site_id,
                first_name=handler.contact.first_name,
                last_name=handler.contact.last_name,
                phone=handler.contact.phone.number,
                email=handler.contact.email,
                company_name=handler.contact.company_name,
                contact_type="Email",
            )
        if signer is None or not signer.user_id:
            signer = Signer(user_id=site_id, first_name="", last_name="", company_name=site_id)

        manifest_reports = []
        signed_count = 0
        for raw_mtn in manifest_tracking_numbers:
            mtn = str(raw_mtn).strip()
            errors = []
            manifest = self.config.manifests.get(mtn)
            if manifest is None:
                manifest_reports.append({
                    "manifestTrackingNumber": mtn,
                    "errors": [{"field": "manifestTrackingNumber", "message": "Manifest not found", "value": mtn}],
                })
                continue
            signatures = self._signatures_for(mtn)
            already = any(s.site_id == site_id and s.site_type == site_type
                          and (site_type != "Transporter" or s.transporter_order == transporter_order)
                          for s in signatures)
            completing_correction = manifest.status == "UnderCorrection"

            if completing_correction:
                if site_type != "Generator":
                    errors.append({"field": "siteType",
                                   "message": "The manifest is under correction and is signed by the industry (Generator) response",
                                   "value": site_type})
            elif already:
                errors.append({"field": "siteId",
                               "message": f"Manifest is already signed by site {site_id}",
                               "value": site_id})
            elif manifest.status not in ("Pending", "Scheduled", "InTransit", "ReadyForSignature", "Signed"):
                errors.append({"field": "manifestTrackingNumber",
                               "message": "Manifest is not ready to be quick signed by handler Site ID",
                               "value": mtn})
            else:
                expected = self._expected_signer(manifest)
                if expected is None:
                    errors.append({"field": "siteId",
                                   "message": f"Manifest is already signed by every required party",
                                   "value": site_id})
                elif site_type != expected[0] or (site_type == "Transporter" and transporter_order != expected[1]):
                    errors.append({"field": "siteType",
                                   "message": "Manifest is not ready to be quick signed by handler Site ID",
                                   "value": f"{site_type} order {transporter_order}"})
                elif manifest.submission_type in ("Image", "DataImage5Copy") and signature_method == "QuickerSign":
                    errors.append({"field": "signatureMethod",
                                   "message": "QuickerSign is not available for an image or data-image manifest",
                                   "value": signature_method})
                else:
                    previous = signatures[-1] if signatures else None
                    if previous is not None:
                        previous_day = self._to_date(previous.printed_signature_date)
                        if previous_day is not None and parsed_day < previous_day:
                            errors.append({
                                "field": "printedSignatureDate",
                                "message": f"Specified paper signature date can't be before {previous.site_id}'s paper signature date",
                                "value": str(printed_signature_date),
                            })

            if errors:
                manifest_reports.append({"manifestTrackingNumber": mtn, "errors": errors})
                continue

            signature = Signature(
                signature_id=self._next_id("signature", "SIG-", 4),
                manifest_tracking_number=mtn,
                site_id=site_id,
                site_type=site_type,
                transporter_order=int(transporter_order) if site_type == "Transporter" else 0,
                printed_signature_name=printed_name,
                printed_signature_date=noon,
                electronic_signature_date=self._now(),
                signature_type="QuickerSign" if signature_method == "QuickerSign" else "QuickSign",
                signature_method=signature_method,
                signer=signer,
                signer_role="Industry",
                on_behalf=False,
                cromerr_activity_id=f"CROMERR-{self.config.counters.get('signature', 1)}",
                cromerr_document_id=f"COR-{mtn}",
                human_readable_document=DocumentInfo(name="cor-tsdf.html", size=1346671, mime_type="TEXT_HTML"),
            )
            self.config.signatures[signature.signature_id] = signature

            if completing_correction:
                self._complete_correction(manifest, signature, parsed_day)
            else:
                self._apply_signature_effect(manifest, signature, parsed_day)
                self._record_version(manifest, signature)
            manifest.updated_date = self._now()
            manifest_reports.append({"manifestTrackingNumber": mtn})
            signed_count += 1

        if signed_count:
            report_id = self._commit_report_id()
        if signed_count == len(manifest_tracking_numbers):
            operation = "Completed"
        elif signed_count == 0:
            operation = "Failed"
        else:
            operation = "PartiallyCompleted"
        envelope = {
            "reportId": report_id,
            "date": self._now(),
            "operationStatus": operation,
            "manifestReports": manifest_reports,
            "signerReport": {
                "printedSignatureName": printed_name,
                "printedSignatureDate": noon,
                "electronicSignatureDate": self._now(),
                "firstName": signer.first_name,
                "lastName": signer.last_name,
                "userId": signer.user_id,
                "warnings": warnings,
            },
            "siteReport": {"siteId": site_id, "siteType": site_type},
        }
        if signed_count == 0 and len(manifest_tracking_numbers) == 1 and manifest_reports:
            first_error = manifest_reports[0]["errors"][0]
            envelope["error"] = self._sign_error_code(first_error["message"])
            envelope["message"] = first_error["message"]
        return envelope

    @staticmethod
    def _sign_error_code(message: str) -> str:
        if message == "Manifest not found":
            return "MANIFEST_NOT_FOUND"
        if "already signed by site" in message:
            return "MANIFEST_ALREADY_SIGNED_BY_SITE"
        if "paper signature date" in message:
            return "SIGNER_OUT_OF_SEQUENCE"
        if "every required party" in message:
            return "MANIFEST_NOT_READY_FOR_SIGNATURE"
        if "not available" in message:
            return "QUICKER_SIGN_NOT_AVAILABLE"
        return "MANIFEST_NOT_READY_FOR_SIGNATURE"

    def _apply_signature_effect(self, manifest: Manifest, signature: Signature, day: date) -> None:
        mtn = manifest.manifest_tracking_number
        if signature.site_type == "Generator":
            if not manifest.shipped_date:
                manifest.shipped_date = f"{day.isoformat()}T00:00:00.000+0000"
            if manifest.status in ("Pending", "Scheduled", "ReadyForSignature"):
                manifest.status = "Signed"
            if self._exception_report_for(mtn) is None:
                basis = self._to_date(manifest.shipped_date) or day
                window = self.config.site_profile.policy_windows
                report = self._new_exception_report(manifest, basis, window)
                self.config.exception_reports[report.exception_report_id] = report
        elif signature.site_type == "Transporter" and signature.transporter_order == 1:
            if manifest.status in ("Signed", "Scheduled", "ReadyForSignature", "Pending"):
                manifest.status = "InTransit"
        elif signature.site_type == "Tsdf":
            manifest.signature_status = True
            manifest.certified_date = signature.printed_signature_date
            manifest.certified_by = signature.signer
            if not manifest.received_date:
                manifest.received_date = f"{day.isoformat()}T00:00:00.000+0000"
            manifest.status = "SignedComplete"
            report = self._exception_report_for(mtn)
            if report is not None and not report.submitted_date:
                del self.config.exception_reports[report.exception_report_id]
            manifest.is_public = self._is_public(manifest)

    def _new_exception_report(self, manifest: Manifest, basis: date, windows: PolicyWindows) -> ExceptionReport:
        report = ExceptionReport(
            exception_report_id=self._next_id("exception_report", "ER-", 4),
            manifest_tracking_number=manifest.manifest_tracking_number,
            basis_date=basis.isoformat(),
            followup_due_date=(basis + timedelta(days=windows.delivery_followup_window_days)).isoformat(),
            followup_contacts=[],
            submission_due_date=(basis + timedelta(days=windows.exception_report_window_days)).isoformat(),
            submitted_date="",
            cover_letter="",
            manifest_copy_attached=False,
            days_late=0,
            status="FOLLOWUP_DUE",
        )
        report.status = self._exception_status(report)
        return report

    def _exception_status(self, report: ExceptionReport) -> str:
        today = self._today()
        if report.submitted_date:
            return "SUBMITTED"
        followup_due = self._to_date(report.followup_due_date)
        submission_due = self._to_date(report.submission_due_date)
        if followup_due is not None and today > followup_due and not report.followup_contacts:
            return "FOLLOWUP_OVERDUE"
        if submission_due is not None and today > submission_due:
            return "OVERDUE"
        if followup_due is not None and today <= followup_due:
            return "FOLLOWUP_DUE"
        return "DUE"

    def _complete_correction(self, manifest: Manifest, signature: Signature, day: date) -> None:
        request = None
        for request_id in manifest.correction_requests:
            candidate = self.config.correction_requests.get(request_id)
            if candidate is not None and candidate.active and candidate.correction_request_status != "Cancelled":
                request = candidate
        if request is not None:
            request.correction_request_status = "IndustryResponded"
            request.active = False
        for version_id in [v.version_id for v in self.config.manifest_versions.values()
                           if v.manifest_tracking_number == manifest.manifest_tracking_number]:
            version = self.config.manifest_versions[version_id]
            if version.version_status == "UnderCorrection":
                del self.config.manifest_versions[version_id]
        signed_versions = [v for v in self.config.manifest_versions.values()
                           if v.manifest_tracking_number == manifest.manifest_tracking_number]
        next_number = max([v.version_number for v in signed_versions] + [1]) + 1
        for version in signed_versions:
            version.active = False
        corrected = ManifestVersion(
            version_id=self._next_id("manifest_version", "MV-", 4),
            manifest_tracking_number=manifest.manifest_tracking_number,
            version_number=next_number,
            version_status="Corrected",
            active=True,
            ppc_status="DataQaCompleted",
            electronic_signature=ElectronicSignature(
                signer=signature.signer,
                signature_date=signature.electronic_signature_date,
                human_readable_document=signature.human_readable_document,
            ),
            epa_site_id=signature.site_id,
            created_date=self._now(),
            updated_date=self._now(),
            updated_by=signature.signer.user_id or signature.site_id,
        )
        self.config.manifest_versions[corrected.version_id] = corrected
        manifest.status = "Corrected"
        manifest.locked = False
        manifest.lock_reason = ""
        manifest.correction_info.version_number = next_number
        manifest.correction_info.active = False
        manifest.ppc_status = "DataQaCompleted"
        manifest.updated_date = self._now()

    # ------------------------------------------------------------------
    # 11. record_discrepancy
    # ------------------------------------------------------------------
    @tool
    def record_discrepancy(self, manifest_tracking_number: Optional[str] = None, line_number: Optional[int] = None,
                           waste_quantity: bool = False, waste_type: bool = False,
                           discrepancy_comments: Optional[str] = None,
                           received_date: Optional[str] = None) -> dict:
        """Record a quantity or type discrepancy on a signed manifest and open the 20-day obligation.

        Args:
            manifest_tracking_number: MTN of the manifest received.
            line_number: waste line carrying the discrepancy.
            waste_quantity: flag a quantity discrepancy.
            waste_type: flag a waste-type discrepancy.
            discrepancy_comments: explanation, required when either flag is true.
            received_date: date the TSDF received the waste; basis date of the 20-day clock.

        Returns:
            The recorded discrepancy with its report id and resolution due date, or a refusal.
        """
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        if not manifest.signature_status:
            return {"error": "MANIFEST_NOT_SIGNED",
                    "message": "A discrepancy may only be recorded on a manifest signed by the designated facility"}
        target = None
        for line in manifest.wastes:
            if line.line_number == line_number:
                target = line
        if target is None:
            return {"error": "WASTE_LINE_NOT_FOUND",
                    "message": f"Waste line {line_number} was not found on manifest {mtn}"}
        comments = str(discrepancy_comments or "")
        if (waste_quantity or waste_type) and not comments:
            return {"error": "DISCREPANCY_COMMENTS_REQUIRED",
                    "message": "discrepancyComments is required when wasteQuantity or wasteType is true"}
        if len(comments) > 255:
            return {"error": "DISCREPANCY_COMMENTS_REQUIRED",
                    "message": "discrepancyComments shall be 255 characters or fewer"}
        discovered = self._to_date(received_date) or self._to_date(manifest.received_date) or self._today()

        target.discrepancy_residue_info = DiscrepancyResidueInfo(
            waste_quantity=bool(waste_quantity),
            waste_type=bool(waste_type),
            discrepancy_comments=comments[:255],
            residue=bool(target.discrepancy_residue_info.residue) if target.discrepancy_residue_info else False,
            residue_comments=target.discrepancy_residue_info.residue_comments if target.discrepancy_residue_info else "",
        )
        manifest.discrepancy = True
        manifest.updated_date = self._now()

        window = self.config.site_profile.policy_windows
        due = discovered + timedelta(days=window.discrepancy_window_days)
        report = self._discrepancy_report_for(mtn)
        if report is None:
            report = DiscrepancyReport(
                report_id=self._next_id("discrepancy_report", "DR-", 4),
                manifest_tracking_number=mtn,
                receiving_facility_id=manifest.designated_facility.site_id if manifest.designated_facility else "",
                discrepancy_types=[],
                discovered_date=discovered.isoformat(),
                resolution_due_date=due.isoformat(),
            )
            self.config.discrepancy_reports[report.report_id] = report
        kinds = list(report.discrepancy_types)
        if waste_quantity and "QUANTITY" not in kinds:
            kinds.append("QUANTITY")
        if waste_type and "WASTE_TYPE" not in kinds:
            kinds.append("WASTE_TYPE")
        if manifest.rejection and "REJECTED_WASTE" not in kinds:
            kinds.append("REJECTED_WASTE")
        report.discrepancy_types = kinds
        if not report.discovered_date:
            report.discovered_date = discovered.isoformat()
            report.resolution_due_date = due.isoformat()
        report.status = self._discrepancy_status(report)
        return {
            "manifestTrackingNumber": mtn,
            "discrepancy": True,
            "report_id": report.report_id,
            "discrepancy_types": report.discrepancy_types,
            "discovered_date": report.discovered_date,
            "resolution_due_date": report.resolution_due_date,
            "status": report.status,
            "waste_line": _camel_dict({
                "lineNumber": target.line_number,
                "discrepancyResidueInfo": target.discrepancy_residue_info.model_dump(),
            }),
        }

    def _discrepancy_status(self, report: DiscrepancyReport) -> str:
        if report.submitted_date:
            return "REPORTED"
        if report.resolved:
            return "RESOLVED"
        due = self._to_date(report.resolution_due_date)
        today = self._today()
        if due is not None and today > due:
            return "REPORT_OVERDUE"
        if due is not None and (due - today).days <= 7:
            return "REPORT_DUE"
        return "OPEN"

    # ------------------------------------------------------------------
    # 12. reject_shipment
    # ------------------------------------------------------------------
    @tool
    def reject_shipment(self, manifest_tracking_number: Optional[str] = None, rejection_type: Optional[str] = None,
                        transporter_on_site: bool = False,
                        alternate_designated_facility_type: Optional[str] = None,
                        alternate_designated_facility: Optional[dict] = None,
                        rejection_comments: Optional[str] = None,
                        line_numbers: Optional[List[int]] = None) -> dict:
        """Reject all or part of a load at the receiving facility.

        Args:
            manifest_tracking_number: MTN of the manifest being rejected.
            rejection_type: FullReject | PartialReject.
            transporter_on_site: whether the transporter was still on site at rejection.
            alternate_designated_facility_type: Generator | Tsdf.
            alternate_designated_facility: Handler-shaped alternate receiving facility.
            rejection_comments: 1-255 character explanation of the rejection.
            line_numbers: waste lines rejected on a partial reject.

        Returns:
            The rejection block with the manifest tracking number, or a refusal.
        """
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        if not manifest.signature_status:
            return {"error": "MANIFEST_NOT_SIGNED",
                    "message": "A shipment may only be rejected on a manifest signed by the designated facility"}
        if rejection_type not in self._codes("rejection_types"):
            return {"error": "INVALID_REJECTION_TYPE",
                    "message": "rejectionType must be FullReject or PartialReject"}
        comments = str(rejection_comments or "")
        if not comments or len(comments) > 255:
            return {"error": "REJECTION_COMMENTS_REQUIRED",
                    "message": "rejectionComments is required and shall be 1-255 characters"}
        if alternate_designated_facility_type not in self._codes("alternate_designated_facility_types"):
            return {"error": "ALTERNATE_FACILITY_REQUIRED",
                    "message": "alternateDesignatedFacilityType must be Generator or Tsdf"}
        facility = self._handler_from_raw(alternate_designated_facility,
                                          alternate_designated_facility_type or "Tsdf")
        if facility is None:
            return {"error": "ALTERNATE_FACILITY_REQUIRED",
                    "message": "An alternate designated facility is required to reject a shipment"}
        rejected_lines: List[int] = []
        if rejection_type == "PartialReject":
            if not isinstance(line_numbers, list) or not line_numbers:
                return {"error": "MISSING_REQUIRED_ELEMENT",
                        "message": "lineNumbers is required for a PartialReject"}
            known = {line.line_number for line in manifest.wastes}
            for number in line_numbers:
                if not isinstance(number, int) or isinstance(number, bool) or number not in known:
                    return {"error": "WASTE_LINE_NOT_FOUND",
                            "message": f"Waste line {number} was not found on manifest {mtn}"}
                rejected_lines.append(int(number))

        generator_signature = None
        for signature in self._signatures_for(mtn):
            if signature.site_type == "Generator":
                generator_signature = signature.signer
        rejection = RejectionInfo(
            transporter_on_site=bool(transporter_on_site),
            rejection_type=rejection_type,
            alternate_designated_facility_type=alternate_designated_facility_type,
            alternate_designated_facility=facility,
            generator_paper_signature=None,
            generator_electronic_signature=generator_signature,
            new_manifest_tracking_numbers=[],
            rejection_comments=comments[:255],
            rejected_line_numbers=sorted(rejected_lines),
        )
        manifest.rejection = True
        manifest.rejection_info = rejection
        if rejection_type == "PartialReject":
            for line in manifest.wastes:
                if line.line_number in rejected_lines:
                    current = line.discrepancy_residue_info or DiscrepancyResidueInfo()
                    line.discrepancy_residue_info = DiscrepancyResidueInfo(
                        waste_quantity=current.waste_quantity,
                        waste_type=current.waste_type,
                        discrepancy_comments=current.discrepancy_comments or comments[:255],
                        residue=current.residue,
                        residue_comments=current.residue_comments,
                    )
        manifest.updated_date = self._now()

        window = self.config.site_profile.policy_windows
        basis = self._to_date(manifest.received_date) or self._today()
        due = basis + timedelta(days=window.discrepancy_window_days)
        report = self._discrepancy_report_for(mtn)
        if report is None:
            report = DiscrepancyReport(
                report_id=self._next_id("discrepancy_report", "DR-", 4),
                manifest_tracking_number=mtn,
                receiving_facility_id=manifest.designated_facility.site_id if manifest.designated_facility else "",
                discrepancy_types=[],
                discovered_date=basis.isoformat(),
                resolution_due_date=due.isoformat(),
            )
            self.config.discrepancy_reports[report.report_id] = report
        if "REJECTED_WASTE" not in report.discrepancy_types:
            report.discrepancy_types = list(report.discrepancy_types) + ["REJECTED_WASTE"]
        report.status = self._discrepancy_status(report)
        return {
            "manifestTrackingNumber": mtn,
            "rejection": True,
            "rejection_info": rejection.model_dump(),
        }

    # ------------------------------------------------------------------
    # 13. create_forwarding_manifest
    # ------------------------------------------------------------------
    @tool
    def create_forwarding_manifest(self, original_manifest_tracking_number: Optional[str] = None,
                                   new_manifest_tracking_number: Optional[str] = None,
                                   destination: Optional[str] = None, designated_facility: Optional[dict] = None,
                                   transporters: Optional[List[dict]] = None,
                                   wastes: Optional[List[dict]] = None) -> dict:
        """Ship rejected waste or container residue onward on a new MTN chained to the original manifest.

        Args:
            original_manifest_tracking_number: MTN of the rejected or residued manifest.
            new_manifest_tracking_number: MTN for the new manifest; allocated by the service when omitted.
            destination: OriginalGenerator | Tsdf.
            designated_facility: Handler-shaped receiving facility for the forwarded waste.
            transporters: ordered Handler-shaped transporters for the new shipment.
            wastes: WasteLine objects for the rejected waste or residue.

        Returns:
            The crud envelope of the new manifest, or a refusal.
        """
        report_id = self._report_id()
        original_mtn = str(original_manifest_tracking_number or "").strip()
        original = self.config.manifests.get(original_mtn)
        if original is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": original_mtn}
        if not (original.rejection or original.residue):
            return {"error": "NO_REJECTION_OR_RESIDUE",
                    "message": "The manifest has no recorded rejection or residue to forward"}
        rejection_mtns = list(original.rejection_info.new_manifest_tracking_numbers) if original.rejection_info else []
        if original.residue_new_manifest_tracking_numbers or rejection_mtns:
            return {"error": "FORWARDING_MANIFEST_ALREADY_EXISTS",
                    "message": "A forwarding manifest already exists for this manifest"}
        if destination not in self._codes("new_manifest_destinations"):
            return {"error": "MISSING_REQUIRED_ELEMENT",
                    "message": "destination must be OriginalGenerator or Tsdf"}
        facility = self._handler_from_raw(designated_facility, "Tsdf") if designated_facility else None
        if designated_facility is not None and facility is None:
            return {"error": "MISSING_REQUIRED_ELEMENT", "message": "designatedFacility.siteId is required"}

        transporter_parties: List[Handler] = []
        if transporters:
            if not isinstance(transporters, list):
                return {"error": "MISSING_REQUIRED_ELEMENT", "message": "transporters shall be an array"}
            orders = set()
            for position, raw in enumerate(transporters):
                party = self._handler_from_raw(raw, "Transporter")
                order = self._clean(raw).get("order")
                if party is None or not isinstance(order, int) or isinstance(order, bool) or order < 1:
                    return {"error": "MISSING_REQUIRED_ELEMENT",
                            "message": f"transporters[{position}] requires a siteId and a positive order"}
                if order in orders:
                    return {"error": "MISSING_REQUIRED_ELEMENT",
                            "message": f"transporter order {order} is duplicated"}
                orders.add(order)
                transporter_parties.append(party.model_copy(update={"order": order}))

        parsed_lines: List[WasteLine] = []
        if wastes is not None:
            parsed_lines, line_errors, _ = self._parse_lines(wastes, [])
            if line_errors:
                return {"error": line_errors[0]["code"], "message": line_errors[0]["message"],
                        "field": line_errors[0]["field"]}

        supplied = str(new_manifest_tracking_number or "").strip()
        if supplied:
            if not MTN_PATTERN.match(supplied):
                return {"error": "MTN_REQUIRED_FOR_SUBMISSION_TYPE",
                        "message": "manifestTrackingNumber must match [0-9]{9}[A-Z]{3}",
                        "reportId": report_id}
            if supplied in self.config.manifests:
                return {"error": "MTN_ALREADY_EXISTS", "message": f"Manifest {supplied} already exists",
                        "reportId": report_id}
            mtn = supplied
        else:
            mtn = self._generate_mtn()
        report_id = self._commit_report_id()

        accepted = self._today().isoformat()
        manifest = Manifest(
            manifest_tracking_number=mtn,
            status="Pending",
            submission_type="FullElectronic",
            origin_type="Service",
            generator=original.generator,
            designated_facility=facility if facility is not None else original.designated_facility,
            transporters=sorted(transporter_parties, key=lambda t: t.order) or list(original.transporters),
            wastes=parsed_lines,
            shipped_date=f"{accepted}T00:00:00.000+0000",
            residue=any(line.discrepancy_residue_info is not None and line.discrepancy_residue_info.residue
                        for line in parsed_lines) or original.residue,
            discrepancy=any(line.discrepancy_residue_info is not None
                            and (line.discrepancy_residue_info.waste_quantity or line.discrepancy_residue_info.waste_type)
                            for line in parsed_lines),
            contains_previous_reject_or_residue=True,
            additional_info=AdditionalInfo(
                original_manifest_tracking_numbers=[original_mtn],
                new_manifest_destination=destination,
                comments=[],
                handling_instructions=f"Forwarding shipment for original manifest {original_mtn}",
            ),
            created_date=self._now(),
            updated_date=self._now(),
        )
        self.config.manifests[mtn] = manifest
        original.residue_new_manifest_tracking_numbers = list(original.residue_new_manifest_tracking_numbers) + [mtn]
        if original.rejection_info is not None:
            original.rejection_info.new_manifest_tracking_numbers = (
                list(original.rejection_info.new_manifest_tracking_numbers) + [mtn]
            )
        original.updated_date = self._now()
        return {
            "reportId": report_id,
            "manifestTrackingNumber": mtn,
            "operationStatus": "Saved",
            "date": self._now(),
            "contains_previous_reject_or_residue": True,
            "additional_info": _camel_dict(manifest.additional_info.model_dump()),
            "errors": [],
            "warnings": [],
        }

    # ------------------------------------------------------------------
    # 14. submit_discrepancy_report
    # ------------------------------------------------------------------
    @tool
    def submit_discrepancy_report(self, manifest_tracking_number: Optional[str] = None,
                                  submitted_date: Optional[str] = None, resolution_notes: Optional[str] = None,
                                  manifest_copy_attached: bool = True) -> dict:
        """File the receiving facility's discrepancy report through e-Manifest.

        Args:
            manifest_tracking_number: MTN of the manifest whose discrepancy is being reported.
            submitted_date: date the report is filed.
            resolution_notes: notes on the reconciliation efforts and outcome.
            manifest_copy_attached: whether a legible copy of the manifest is attached.

        Returns:
            The filed report with its status and any late-filing warning, or a refusal.
        """
        mtn = str(manifest_tracking_number or "").strip()
        if mtn not in self.config.manifests:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        report = self._discrepancy_report_for(mtn)
        if report is None:
            return {"error": "DISCREPANCY_NOT_FOUND",
                    "message": f"No discrepancy is recorded for manifest {mtn}"}
        if report.resolved:
            return {"error": "DISCREPANCY_ALREADY_RESOLVED",
                    "message": "The discrepancy was reconciled with the generator or transporter; no report is required"}
        if report.submitted_date:
            return {"error": "REPORT_ALREADY_SUBMITTED",
                    "message": f"A discrepancy report for manifest {mtn} has already been submitted"}
        filed = self._to_date(submitted_date) or self._today()
        due = self._to_date(report.resolution_due_date)
        days_late = max(0, (filed - due).days) if due is not None else 0
        warnings = []
        if days_late > 0:
            warnings.append({
                "code": "DISCREPANCY_REPORT_LATE",
                "message": f"The discrepancy report was filed {days_late} day(s) after the 20-day deadline",
                "value": filed.isoformat(),
            })
        report.submitted_date = filed.isoformat()
        report.resolution_notes = str(resolution_notes or "")
        report.manifest_copy_attached = bool(manifest_copy_attached)
        report.days_late = days_late
        report.status = "REPORTED"
        return {
            "report_id": report.report_id,
            "manifest_tracking_number": mtn,
            "status": report.status,
            "submitted_date": report.submitted_date,
            "resolution_due_date": report.resolution_due_date,
            "days_late": days_late,
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # 15. list_discrepancy_reports
    # ------------------------------------------------------------------
    @tool
    def list_discrepancy_reports(self, manifest_tracking_number: Optional[str] = None,
                                 status: Optional[str] = None, overdue_only: bool = False) -> dict:
        """Track the receiving facility's discrepancy obligations.

        Args:
            manifest_tracking_number: restrict to one manifest.
            status: OPEN | RESOLVED | REPORT_DUE | REPORTED | REPORT_OVERDUE.
            overdue_only: restrict to reports past their resolution due date.

        Returns:
            The matching discrepancy reports with days remaining and the overdue count.
        """
        today = self._today()
        rows = []
        for report_id in sorted(self.config.discrepancy_reports):
            report = self.config.discrepancy_reports[report_id]
            if manifest_tracking_number is not None and report.manifest_tracking_number != str(manifest_tracking_number).strip():
                continue
            computed = self._discrepancy_status(report)
            if status is not None and computed != status:
                continue
            due = self._to_date(report.resolution_due_date)
            days_remaining = (due - today).days if due is not None else 0
            if overdue_only and not (days_remaining < 0 and not report.submitted_date):
                continue
            rows.append({
                "report_id": report.report_id,
                "manifest_tracking_number": report.manifest_tracking_number,
                "receiving_facility_id": report.receiving_facility_id,
                "discrepancy_types": list(report.discrepancy_types),
                "discovered_date": report.discovered_date,
                "resolution_due_date": report.resolution_due_date,
                "days_remaining": days_remaining,
                "resolved": report.resolved,
                "submitted_date": report.submitted_date,
                "status": computed,
            })
        return {
            "as_of": self.config.site_profile.today,
            "discrepancy_reports": rows,
            "overdue_count": len([r for r in rows if r["status"] == "REPORT_OVERDUE"]),
        }

    # ------------------------------------------------------------------
    # 16. record_delivery_followup
    # ------------------------------------------------------------------
    @tool
    def record_delivery_followup(self, manifest_tracking_number: Optional[str] = None,
                                 contacted_party: Optional[str] = None, contacted_date: Optional[str] = None,
                                 outcome: Optional[str] = None) -> dict:
        """Record the 45-day contact with the transporter or designated facility.

        Args:
            manifest_tracking_number: MTN whose signed return copy has not arrived.
            contacted_party: Transporter | DesignatedFacility.
            contacted_date: date the contact was made.
            outcome: result of the contact attempt.

        Returns:
            The exception report's contact list and status, or a refusal.
        """
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        if contacted_party not in ("Transporter", "DesignatedFacility"):
            return {"error": "MISSING_REQUIRED_ELEMENT",
                    "message": "contactedParty must be Transporter or DesignatedFacility"}
        if manifest.signature_status:
            return {"error": "MANIFEST_ALREADY_COMPLETE",
                    "message": "The signed return copy has arrived; no delivery follow-up is required"}
        window = self.config.site_profile.policy_windows
        basis = self._to_date(manifest.shipped_date)
        if basis is None:
            return {"error": "FOLLOWUP_NOT_YET_DUE",
                    "message": "The manifest has no acceptance date to run the 45-day window from"}
        due = basis + timedelta(days=window.delivery_followup_window_days)
        if self._today() < due:
            return {"error": "FOLLOWUP_NOT_YET_DUE",
                    "message": "The 45-day delivery follow-up window has not elapsed for this manifest",
                    "followup_due_date": due.isoformat()}
        report = self._exception_report_for(mtn)
        if report is None:
            report = self._new_exception_report(manifest, basis, window)
            self.config.exception_reports[report.exception_report_id] = report
        contacted = self._to_date(contacted_date) or self._today()
        report.followup_contacts = list(report.followup_contacts) + [FollowupContact(
            party=contacted_party,
            contacted_date=contacted.isoformat(),
            outcome=str(outcome or ""),
        )]
        report.status = self._exception_status(report)
        return {
            "manifest_tracking_number": mtn,
            "exception_report_id": report.exception_report_id,
            "followup_contacts": [contact.model_dump() for contact in report.followup_contacts],
            "status": report.status,
        }

    # ------------------------------------------------------------------
    # 17. submit_exception_report
    # ------------------------------------------------------------------
    @tool
    def submit_exception_report(self, manifest_tracking_number: Optional[str] = None,
                                submitted_date: Optional[str] = None, cover_letter: Optional[str] = None,
                                manifest_copy_attached: bool = True,
                                override_reason: Optional[str] = None) -> dict:
        """File the generator's exception report when the signed return copy never arrived.

        Args:
            manifest_tracking_number: MTN whose signed return copy never arrived.
            submitted_date: date the report is filed.
            cover_letter: signed explanation of the efforts taken to locate the waste.
            manifest_copy_attached: must be true; a legible manifest copy is required.
            override_reason: reason permitting an early filing without a 45-day follow-up.

        Returns:
            The filed exception report with any late-filing warning, or a refusal.
        """
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        if manifest.signature_status:
            return {"error": "EXCEPTION_REPORT_NOT_DUE",
                    "message": "The signed return copy has arrived; no exception report is required"}
        if not cover_letter or not str(cover_letter).strip():
            return {"error": "COVER_LETTER_REQUIRED",
                    "message": "A cover letter explaining the efforts taken is required"}
        if not manifest_copy_attached:
            return {"error": "MANIFEST_COPY_REQUIRED",
                    "message": "A legible copy of the manifest must be attached (40 CFR 262.42(a)(2)(i))"}
        window = self.config.site_profile.policy_windows
        basis = self._to_date(manifest.shipped_date)
        generator_signed = any(s.site_type == "Generator" for s in self._signatures_for(mtn))
        if basis is None or not generator_signed:
            return {"error": "EXCEPTION_REPORT_NOT_DUE",
                    "message": "The manifest has no acceptance date to run the 60-day window from"}
        report = self._exception_report_for(mtn)
        if report is not None and report.submitted_date:
            return {"error": "REPORT_ALREADY_SUBMITTED",
                    "message": f"An exception report for manifest {mtn} has already been submitted"}
        due = self._to_date(report.submission_due_date) if report is not None else None
        if due is None:
            due = basis + timedelta(days=window.exception_report_window_days)
        contacted = bool(report.followup_contacts) if report is not None else False
        filed = self._to_date(submitted_date) or self._today()
        if self._today() < due and not contacted:
            if not override_reason or not str(override_reason).strip():
                return {"error": "EXCEPTION_REPORT_NOT_DUE",
                        "message": "The 60-day exception-report point has not been reached and no 45-day follow-up was recorded",
                        "submission_due_date": due.isoformat()}
        if report is None:
            report = self._new_exception_report(manifest, basis, window)
            self.config.exception_reports[report.exception_report_id] = report
        days_late = max(0, (filed - due).days) if due is not None else 0
        warnings = []
        if days_late > 0:
            warnings.append({
                "code": "EXCEPTION_REPORT_LATE",
                "message": f"The exception report was filed {days_late} day(s) after the 60-day deadline",
                "value": filed.isoformat(),
            })
        report.submitted_date = filed.isoformat()
        report.cover_letter = str(cover_letter)
        report.manifest_copy_attached = True
        report.override_reason = str(override_reason or "")
        report.days_late = days_late
        report.status = "SUBMITTED"
        return {
            "exception_report_id": report.exception_report_id,
            "manifest_tracking_number": mtn,
            "basis_date": report.basis_date,
            "followup_due_date": report.followup_due_date,
            "submission_due_date": report.submission_due_date,
            "submitted_date": report.submitted_date,
            "manifest_copy_attached": report.manifest_copy_attached,
            "status": report.status,
            "days_late": days_late,
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # 18. list_exception_reports
    # ------------------------------------------------------------------
    @tool
    def list_exception_reports(self, status: Optional[str] = None, overdue_only: bool = False) -> dict:
        """Track the generator's 45-day contact and 60-day exception-report obligations.

        Args:
            status: FOLLOWUP_DUE | FOLLOWUP_OVERDUE | DUE | SUBMITTED | OVERDUE.
            overdue_only: restrict to reports past their submission due date.

        Returns:
            The matching exception reports with their due dates and the overdue count.
        """
        today = self._today()
        rows = []
        for report_id in sorted(self.config.exception_reports):
            report = self.config.exception_reports[report_id]
            computed = self._exception_status(report)
            if status is not None and computed != status:
                continue
            due = self._to_date(report.submission_due_date)
            days_remaining = (due - today).days if due is not None else 0
            if overdue_only and computed != "OVERDUE":
                continue
            rows.append({
                "exception_report_id": report.exception_report_id,
                "manifest_tracking_number": report.manifest_tracking_number,
                "basis_date": report.basis_date,
                "followup_due_date": report.followup_due_date,
                "followup_contact_count": len(report.followup_contacts),
                "submission_due_date": report.submission_due_date,
                "submitted_date": report.submitted_date,
                "days_remaining": days_remaining,
                "status": computed,
            })
        return {
            "as_of": self.config.site_profile.today,
            "exception_reports": rows,
            "overdue_count": len([r for r in rows if r["status"] == "OVERDUE"]),
        }

    # ------------------------------------------------------------------
    # 19. record_correction_request
    # ------------------------------------------------------------------
    @tool
    def record_correction_request(self, manifest_tracking_number: Optional[str] = None,
                                  initiator_state: Optional[str] = None,
                                  correction_request_date: Optional[str] = None,
                                  sections: Optional[List[dict]] = None,
                                  correction_request_status: str = "Sent") -> dict:
        """Record a state agency's correction request against a signed manifest.

        Args:
            manifest_tracking_number: MTN of the manifest the state disputes.
            initiator_state: two-character code of the requesting state agency.
            correction_request_date: date the state raised the request; basis of the response clock.
            sections: {sectionNumber, comments} the disputed manifest sections.
            correction_request_status: NotSent | Sent | IndustryResponded | Cancelled.

        Returns:
            The recorded correction request with its response due date, or a refusal.
        """
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        if manifest.locked:
            return {"error": "MANIFEST_LOCKED", "lock_reason": manifest.lock_reason,
                    "message": "Manifest is locked and cannot be corrected"}
        if not manifest.signature_status:
            return {"error": "MANIFEST_NOT_SIGNED",
                    "message": "A correction request may only be recorded on a signed manifest"}
        for request_id in manifest.correction_requests:
            existing = self.config.correction_requests.get(request_id)
            if existing is not None and existing.active and existing.correction_request_status != "Cancelled":
                return {"error": "CORRECTION_REQUEST_ALREADY_OPEN",
                        "message": "An open correction request already exists for this manifest",
                        "correction_request_id": existing.correction_request_id}
        if not isinstance(initiator_state, str) or len(initiator_state.strip()) != 2 or not initiator_state.strip().isalpha():
            return {"error": "INVALID_STATE_CODE",
                    "message": "initiatorState must be a two-character alphabetic state code"}
        if correction_request_status not in self._codes("correction_request_statuses"):
            return {"error": "MISSING_REQUIRED_ELEMENT",
                    "message": "correctionRequestStatus must be NotSent, Sent, IndustryResponded or Cancelled"}
        if not isinstance(sections, list) or not sections:
            return {"error": "MISSING_REQUIRED_ELEMENT",
                    "message": "sections must list at least one disputed manifest section"}
        parsed_sections: List[CorrectionSection] = []
        for position, raw in enumerate(sections):
            data = self._clean(raw)
            number = data.get("section_number")
            if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                return {"error": "MISSING_REQUIRED_ELEMENT",
                        "message": f"sections[{position}].sectionNumber is required and shall be a positive integer"}
            parsed_sections.append(CorrectionSection(section_number=number,
                                                     comments=str(data.get("comments") or "")))
        raised = self._to_date(correction_request_date)
        if raised is None:
            return {"error": "INVALID_DATE_FORMAT",
                    "message": "correctionRequestDate must be an ISO-8601 date or timestamp"}
        window = self.config.site_profile.policy_windows
        due = raised + timedelta(days=window.state_correction_response_days)
        request = CorrectionRequest(
            correction_request_id=self._next_id("correction_request", "CR-", 4),
            manifest_tracking_number=mtn,
            initiator_state=StateCode(code=initiator_state.strip().upper(),
                                      name=self._describe("site_types", initiator_state.strip().upper())),
            correction_request_status=correction_request_status,
            correction_request_date=raised.isoformat(),
            response_due_date=due.isoformat(),
            sections=parsed_sections,
            active=correction_request_status != "Cancelled",
        )
        self.config.correction_requests[request.correction_request_id] = request
        manifest.correction_requests = list(manifest.correction_requests) + [request.correction_request_id]
        manifest.correction_info = CorrectionInfo(
            version_number=manifest.correction_info.version_number,
            active=True,
            ppc_active=False,
            epa_site_id=manifest.designated_facility.site_id if manifest.designated_facility else "",
            initiator_role="State",
            update_role="Industry",
        )
        manifest.ppc_status = "PendingIndustryCorrections"
        manifest.updated_date = self._now()
        return {
            "correction_request_id": request.correction_request_id,
            "manifest_tracking_number": mtn,
            "initiator_state": request.initiator_state.model_dump(),
            "correction_request_status": request.correction_request_status,
            "correction_request_date": request.correction_request_date,
            "response_due_date": request.response_due_date,
            "sections": [section.model_dump() for section in request.sections],
            "active": request.active,
        }

    # ------------------------------------------------------------------
    # 20. submit_manifest_correction
    # ------------------------------------------------------------------
    @tool
    def submit_manifest_correction(self, manifest_tracking_number: Optional[str] = None,
                                   correction_request_id: Optional[str] = None,
                                   corrected_fields: Optional[dict] = None,
                                   comments: Optional[str] = None,
                                   submitted_date: Optional[str] = None) -> dict:
        """Answer an open state correction request by correcting only the disputed sections.

        Args:
            manifest_tracking_number: MTN under correction.
            correction_request_id: the open correction request being answered.
            corrected_fields: dotted manifest paths mapped to new values.
            comments: industry response comments.
            submitted_date: date the correction is submitted.

        Returns:
            The correction envelope with the current version number, or a refusal.
        """
        report_id = self._report_id()
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        if manifest.status == "UnderCorrection":
            return {"error": "MANIFEST_ALREADY_UNDER_CORRECTION",
                    "message": "The manifest is already under correction"}
        request = self.config.correction_requests.get(str(correction_request_id or "").strip())
        if (request is None or request.manifest_tracking_number != mtn or not request.active
                or request.correction_request_status == "Cancelled"):
            return {"error": "NO_OPEN_CORRECTION_REQUEST",
                    "message": "There is no open correction request for this manifest"}
        if not isinstance(corrected_fields, dict) or not corrected_fields:
            return {"error": "MISSING_REQUIRED_ELEMENT",
                    "message": "correctedFields must map at least one disputed path to its new value"}

        allowed = []
        for section in request.sections:
            for prefix in CORRECTION_SECTION_FIELDS.get(section.section_number, []):
                if prefix not in allowed:
                    allowed.append(prefix)
        for path in corrected_fields:
            head = str(path).split(".")[0].strip()
            head = _snake(re.sub(r"\[.*$", "", head))
            if head not in allowed:
                return {"error": "SECTION_NOT_UNDER_CORRECTION",
                        "message": f"Field {path} is not in a section disputed by the state",
                        "field": str(path)}

        snapshot = manifest.model_dump()
        applied: Dict[str, str] = {}
        for path, value in corrected_fields.items():
            text = str(path)
            head = text.split(".")[0]
            key = _snake(re.sub(r"\[.*$", "", head)) + text[len(head):]
            if not self._apply_correction(manifest, text, value):
                for field_name, original in snapshot.items():
                    setattr(manifest, field_name, original)
                return {"error": "SECTION_NOT_UNDER_CORRECTION",
                        "message": f"Field {path} could not be corrected on this manifest",
                        "field": text}
            applied[key] = str(value)

        report_id = self._commit_report_id()
        submitted = self._to_date(submitted_date) or self._today()
        request.corrected_fields = {k: v for k, v in applied.items()}
        request.response_comments = str(comments or "")
        request.responded_date = submitted.isoformat()
        request.correction_request_status = "IndustryResponded"
        version = ManifestVersion(
            version_id=self._next_id("manifest_version", "MV-", 4),
            manifest_tracking_number=mtn,
            version_number=0,
            version_status="UnderCorrection",
            active=False,
            ppc_status="PendingIndustryCorrections",
            epa_site_id=manifest.generator.site_id if manifest.generator else self.config.site_profile.site_id,
            created_date=self._now(),
            updated_date=self._now(),
            updated_by=self.config.site_profile.site_id,
        )
        self.config.manifest_versions[version.version_id] = version
        manifest.status = "UnderCorrection"
        manifest.locked = True
        manifest.lock_reason = "EpaCorrection"
        manifest.correction_info = CorrectionInfo(
            version_number=manifest.correction_info.version_number,
            active=True,
            ppc_active=False,
            epa_site_id=manifest.generator.site_id if manifest.generator else self.config.site_profile.site_id,
            initiator_role="State",
            update_role="Industry",
        )
        manifest.ppc_status = "IndustryCorrected"
        manifest.updated_date = self._now()
        current = max([v.version_number for v in self.config.manifest_versions.values()
                       if v.manifest_tracking_number == mtn and v.version_status == "Signed"] + [1])
        return {
            "reportId": report_id,
            "manifestTrackingNumber": mtn,
            "operationStatus": "CorrectionCreated",
            "date": self._now(),
            "currentVersionNumber": current,
            "status": "UnderCorrection",
            "correction_request_id": request.correction_request_id,
            "corrected_fields": dict(request.corrected_fields),
            "errors": [],
            "warnings": [],
        }

    # ------------------------------------------------------------------
    # 21. list_manifest_versions
    # ------------------------------------------------------------------
    @tool
    def list_manifest_versions(self, manifest_tracking_number: Optional[str] = None) -> dict:
        """Inspect the correction version chain of a manifest.

        Args:
            manifest_tracking_number: MTN whose version chain is requested.

        Returns:
            The Correction Details envelope, or MANIFEST_NOT_FOUND.
        """
        mtn = str(manifest_tracking_number or "").strip()
        manifest = self.config.manifests.get(mtn)
        if manifest is None:
            return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                    "manifest_tracking_number": mtn}
        versions = [v for v in self.config.manifest_versions.values() if v.manifest_tracking_number == mtn]
        if not self._signatures_for(mtn):
            versions = []
        rows = []
        for version in sorted(versions, key=lambda v: (v.version_number, v.version_id), reverse=True):
            if manifest.status == "Corrected" and version.version_status == "UnderCorrection":
                continue
            row = {
                "status": version.version_status,
                "versionNumber": version.version_number,
                "active": version.active,
                "ppcStatus": version.ppc_status,
                "ppcActive": version.ppc_status in ("PendingDataQc", "PendingDataQa", "PendingIndustryCorrections"),
                "electronicSignature": version.electronic_signature.model_dump() if version.electronic_signature else None,
                "epaSiteId": version.epa_site_id,
                "createdDate": version.created_date,
                "updatedDate": version.updated_date,
                "updatedBy": version.updated_by,
            }
            rows.append(row)
        return {"manifestTrackingNumber": mtn, "emanifestVersions": rows}

    # ------------------------------------------------------------------
    # 22. submit_biennial_report
    # ------------------------------------------------------------------
    @tool
    def submit_biennial_report(self, reporting_year: Optional[int] = None,
                               submitted_date: Optional[str] = None,
                               include_manifests: Optional[List[str]] = None) -> dict:
        """File the large-quantity generator's March 1 EPA Form 8700-13 A/B.

        Args:
            reporting_year: the reporting cycle year.
            submitted_date: date the report is filed.
            include_manifests: MTNs to include; defaults to every br=true line in the reporting year.

        Returns:
            The filed report with its waste-line rows and on-time flag, or a refusal.
        """
        if self.config.site_profile.generator_size_category != "LQG":
            return {"error": "NOT_A_LARGE_QUANTITY_GENERATOR",
                    "message": "Only large quantity generators file a biennial report (40 CFR 262.41(a))"}
        if not isinstance(reporting_year, int) or isinstance(reporting_year, bool) or reporting_year < 2000:
            return {"error": "MISSING_REQUIRED_ELEMENT", "message": "reportingYear is required"}
        report_id = f"BR-{reporting_year}"
        existing = self.config.biennial_reports.get(report_id)
        if existing is not None and existing.submitted_date:
            return {"error": "REPORT_ALREADY_SUBMITTED",
                    "message": f"A biennial report for {reporting_year} has already been submitted"}

        selected = None
        if include_manifests is not None:
            if not isinstance(include_manifests, list):
                return {"error": "MISSING_REQUIRED_ELEMENT",
                        "message": "include_manifests shall be an array of manifest tracking numbers"}
            selected = []
            for raw in include_manifests:
                mtn = str(raw).strip()
                if mtn not in self.config.manifests:
                    return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                            "manifest_tracking_number": mtn}
                if mtn not in selected:
                    selected.append(mtn)

        rows: List[BiennialReportLine] = []
        for mtn in sorted(self.config.manifests):
            manifest = self.config.manifests[mtn]
            if selected is not None and mtn not in selected:
                continue
            if selected is None:
                basis = (self._to_date(manifest.shipped_date)
                         or self._to_date(manifest.certified_date)
                         or self._to_date(manifest.created_date))
                if basis is None or basis.year != reporting_year:
                    continue
            for line in sorted(manifest.wastes, key=lambda l: l.line_number):
                if not line.br:
                    continue
                info = line.br_info
                if info is None or not info.form_code.code or not info.source_code.code or line.management_method is None:
                    return {"error": "MISSING_BR_INFO",
                            "message": f"Waste line {line.line_number} is flagged for biennial reporting but has no form code, source code or management method",
                            "entity_ref": f"{mtn}#{line.line_number}"}
                quantity = line.quantity
                rows.append(BiennialReportLine(
                    manifest_tracking_number=mtn,
                    line_number=line.line_number,
                    epa_waste_codes=[code.code for code in line.hazardous_waste.federal_waste_codes],
                    form_code=info.form_code,
                    source_code=info.source_code,
                    generation_quantity=quantity.quantity if quantity else 0.0,
                    unit_of_measurement=quantity.unit_of_measurement if quantity else CodeDescription(),
                    density=info.density,
                    density_unit_of_measurement=info.density_unit_of_measurement,
                    waste_minimization_code=info.waste_minimization_code,
                    management_method=line.management_method,
                ))

        filed = self._to_date(submitted_date) or self._today()
        due = date(reporting_year + 1, 3, 1)
        report = BiennialReport(
            report_id=report_id,
            reporting_year=reporting_year,
            site_id=self.config.site_profile.site_id,
            form="EPA Form 8700-13 A/B",
            due_date=due.isoformat(),
            waste_lines=rows,
            total_generated_quantity=sum(row.generation_quantity for row in rows),
            submitted_date=filed.isoformat(),
            status="SUBMITTED",
        )
        self.config.biennial_reports[report_id] = report
        return {
            "report_id": report_id,
            "reporting_year": reporting_year,
            "site_id": report.site_id,
            "form": report.form,
            "due_date": report.due_date,
            "submitted_date": report.submitted_date,
            "on_time": filed <= due,
            "status": report.status,
            "total_generated_quantity": report.total_generated_quantity,
            "waste_lines": [row.model_dump() for row in rows],
        }

    # ------------------------------------------------------------------
    # 23. list_deadlines
    # ------------------------------------------------------------------
    @tool
    def list_deadlines(self, category: Optional[str] = None, horizon_days: int = 30,
                       include_overdue: bool = True,
                       manifest_tracking_number: Optional[str] = None) -> dict:
        """Present the dated inventory of every statutory clock.

        Args:
            category: DELIVERY_FOLLOWUP | EXCEPTION_REPORT | DISCREPANCY_REPORT | DISCREPANCY_RESOLUTION | CORRECTION_RESPONSE | BIENNIAL_REPORT | RECORD_RETENTION.
            horizon_days: how many days ahead to include.
            include_overdue: include already-overdue deadlines.
            manifest_tracking_number: restrict to deadlines belonging to one manifest.

        Returns:
            The matching deadlines with the overdue and due-soon counts.
        """
        today = self._today()
        try:
            horizon = max(0, int(horizon_days))
        except (TypeError, ValueError):
            horizon = 30
        rows = []
        for row in self._deadline_rows():
            if category is not None and row.category != category:
                continue
            if manifest_tracking_number is not None and row.manifest_tracking_number != str(manifest_tracking_number).strip():
                continue
            due = self._to_date(row.due_date)
            if due is None:
                continue
            if due > today + timedelta(days=horizon):
                continue
            if due < today and not include_overdue:
                continue
            rows.append(row.model_dump())
        return {
            "as_of": self.config.site_profile.today,
            "deadlines": rows,
            "overdue_count": len([r for r in rows if r["status"] == "OVERDUE"]),
            "due_soon_count": len([r for r in rows if r["status"] == "DUE_SOON"]),
        }

    # ------------------------------------------------------------------
    # 24. check_compliance
    # ------------------------------------------------------------------
    @tool
    def check_compliance(self, manifest_tracking_number: Optional[str] = None) -> dict:
        """Audit one manifest or the whole site against every statutory clock and record-keeping duty.

        Args:
            manifest_tracking_number: audit a single manifest; omit to audit the whole site.

        Returns:
            The violations and warnings with their cited regulations, or MANIFEST_NOT_FOUND.
        """
        mtn_filter = None
        if manifest_tracking_number is not None:
            mtn_filter = str(manifest_tracking_number).strip()
            if mtn_filter not in self.config.manifests:
                return {"error": "MANIFEST_NOT_FOUND", "message": "Manifest not found",
                        "manifest_tracking_number": mtn_filter}
        scope = ({"manifest_tracking_number": mtn_filter} if mtn_filter
                 else {"site_id": self.config.site_profile.site_id})
        today = self._today()
        windows = self.config.site_profile.policy_windows
        violations: List[dict] = []
        warnings: List[dict] = []
        deadlines = self._deadline_rows()

        def add(bucket: List[dict], code: str, message: str, regulation: str, entity_ref: str) -> None:
            bucket.append({"code": code, "message": message[:255], "regulation": regulation,
                           "entity_ref": entity_ref})

        def in_scope(entity_ref: str, mtn: str) -> bool:
            if mtn_filter is None:
                return True
            if mtn == mtn_filter:
                return True
            return entity_ref.startswith(f"{mtn_filter}#")

        for row in deadlines:
            if row.manifest_tracking_number and not in_scope(row.manifest_tracking_number, row.manifest_tracking_number):
                continue
            if row.status != "OVERDUE":
                continue
            if row.category == "DELIVERY_FOLLOWUP":
                add(violations, "DELIVERY_FOLLOWUP_MISSING",
                    f"No 45-day delivery follow-up has been recorded for manifest {row.manifest_tracking_number} (basis {row.basis_date}).",
                    "40 CFR 262.42(a)(1)", row.manifest_tracking_number)
            elif row.category == "EXCEPTION_REPORT":
                add(violations, "EXCEPTION_REPORT_MISSING",
                    f"No exception report has been filed for manifest {row.manifest_tracking_number} despite the 60-day deadline of {row.due_date}.",
                    "40 CFR 262.42(a)(2)/(b)", row.manifest_tracking_number)
            elif row.category == "DISCREPANCY_REPORT":
                report = self.config.discrepancy_reports.get(row.entity_ref)
                kinds = ",".join(report.discrepancy_types) if report else ""
                add(violations, "DISCREPANCY_REPORT_OVERDUE",
                    f"A significant discrepancy ({kinds}) was received {report.discovered_date if report else row.basis_date} and has not been resolved or reported.",
                    "40 CFR 264.72(d)", row.entity_ref)

        for request_id in sorted(self.config.correction_requests):
            request = self.config.correction_requests[request_id]
            if not request.active or request.correction_request_status in ("IndustryResponded", "Cancelled"):
                continue
            if not in_scope(request_id, request.manifest_tracking_number):
                continue
            due = self._to_date(request.response_due_date)
            if due is not None and today > due:
                add(violations, "CORRECTION_RESPONSE_OVERDUE",
                    f"The state correction request of {request.correction_request_date} has not been answered.",
                    "40 CFR 264.71 / state program", request_id)

        for mtn in sorted(self.config.manifests):
            manifest = self.config.manifests[mtn]
            if not in_scope(mtn, mtn):
                continue
            signatures = self._signatures_for(mtn)
            types = [s.site_type for s in signatures]
            transporter_orders = sorted(t.order for t in manifest.transporters)
            problem = ""
            if "Tsdf" in types and not any(s.site_type == "Transporter"
                                           for s in signatures) and transporter_orders:
                problem = "the designated facility signed before a transporter"
            if "Transporter" in types and "Generator" not in types:
                problem = "a transporter signed before the generator"
            if "Generator" in types and types[0] != "Generator":
                problem = "the first signature on the manifest is not the generator's"
            signed_orders = sorted(s.transporter_order for s in signatures if s.site_type == "Transporter")
            if signed_orders and signed_orders[0] != 1:
                problem = "a later transporter signed before transporter 1"
            dates = [self._to_date(s.printed_signature_date) for s in signatures]
            dates = [d for d in dates if d is not None]
            if dates != sorted(dates) and not problem:
                problem = "a signature is dated before the previous signer's signature date"
            if problem:
                add(violations, "SIGNATURE_OUT_OF_SEQUENCE",
                    f"Manifest {mtn} has a signature out of sequence: {problem}.",
                    "40 CFR 262.20(b) / e-Manifest sign sequence", mtn)
            for signature in signatures:
                handler = self.config.handlers.get(signature.site_id)
                if handler is not None and not handler.can_esign:
                    add(violations, "ESIGN_NOT_AUTHORIZED",
                        f"Manifest {mtn} was signed by {signature.site_id}, which has no user authorised to electronically sign.",
                        "40 CFR 262.25 / e-Manifest sign service", signature.signature_id)
            if manifest.submission_type in ("Image", "DataImage5Copy") and not manifest.manifest_tracking_number:
                add(violations, "MTN_MISSING",
                    f"A {manifest.submission_type} manifest was submitted without a manifest tracking number.",
                    "e-Manifest save service", mtn)
            retention = self._retention_due(manifest)
            if retention is not None and today > retention and windows.retention_years > 0:
                add(violations, "RECORD_RETENTION_LAPSED",
                    f"The 3-year retention window for manifest {mtn} closed on {retention.isoformat()}.",
                    "40 CFR 262.40", mtn)
            for line in sorted(manifest.wastes, key=lambda l: l.line_number):
                if not line.br:
                    continue
                info = line.br_info
                if info is None or not info.form_code.code or not info.source_code.code or line.management_method is None:
                    add(warnings, "BR_INFO_INCOMPLETE",
                        f"Waste line {line.line_number} is flagged for biennial reporting but has no form code, source code or management method.",
                        "40 CFR 262.41", f"{mtn}#{line.line_number}")

        for row in deadlines:
            if row.category != "BIENNIAL_REPORT" or row.status != "OVERDUE":
                continue
            year = row.entity_ref.replace("BR-", "")
            if not in_scope(row.entity_ref, row.entity_ref):
                continue
            add(warnings, "BIENNIAL_REPORT_OVERDUE",
                f"The biennial report for reporting year {year} was due {row.due_date} and has not been submitted.",
                "40 CFR 262.41(a)", row.entity_ref)

        violations.sort(key=lambda item: (item["entity_ref"], item["code"]))
        warnings.sort(key=lambda item: (item["entity_ref"], item["code"]))
        return {
            "as_of": self.config.site_profile.today,
            "scope": scope,
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = HazardousWasteManifestDesk
