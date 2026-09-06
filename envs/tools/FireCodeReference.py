"""FireCodeReference — fire code reference and compliance-mapping environment.

The corpus (NFPA 72 2022, UL 827 9th Ed., Travis County Fire Code) is seeded and
immutable. The workspace tracks user annotations and device-to-section compliance
maps and produces a compliance gap report driven by the mandatory seed rules.
"""

import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

LAYER_ORDER = ["detection", "off_premises_signaling", "supervising_station"]
VALID_LAYERS = set(LAYER_ORDER)
VALID_ADOPTION_STATUSES = {"published", "draft"}
VALID_REQUIREMENT_TYPES = {"mandatory", "recommended"}
VALID_COMPLIANCE_STATUSES = {"draft", "in_review", "compliant", "non_compliant", "not_applicable"}
STATUS_ORDER = ["draft", "in_review", "compliant", "non_compliant", "not_applicable"]
VALID_DEVICE_CATEGORIES = {
    "smoke_detector",
    "heat_detector",
    "duct_detector",
    "air_sampling_detector",
    "flame_detector",
    "fire_gas_detector",
    "manual_pull_station",
    "waterflow_switch",
    "valve_supervision_switch",
    "control_unit",
    "wireless_initiating_device",
    "off_premises_transmitter",
    "notification_appliance",
}
SECTION26_2_TRANSMISSION = frozenset({
    "sec_nfpa72_26_2_1",
    "sec_nfpa72_26_2_2",
    "sec_nfpa72_26_2_3",
})
CHAPTER12_PATHWAY_CLASS = frozenset({
    "sec_nfpa72_12_3_2",
    "sec_nfpa72_12_3_3",
    "sec_nfpa72_12_3_4",
    "sec_nfpa72_12_3_5",
    "sec_nfpa72_12_3_6",
    "sec_nfpa72_12_3_7",
})
_RELATION_ORDER = {"mandates": 0, "implements": 1, "adopts": 2, "referenced_by": 3, "related": 4}
_CLASS_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "X": 5}


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Document(BaseModel):
    """Top-level immutable code artifact that groups chapters/sections."""

    id: str = Field(..., description="Primary key, e.g. doc_nfpa72_2022")
    code_key: str = Field(..., description="One of nfpa_72, ul_827, travis_county_fire_code")
    title: str = Field(..., description="Full document title")
    edition: str = Field(..., description="Edition string")
    publisher: str = Field(..., description="Publishing body")
    has_chapters: bool = Field(..., description="True when the document groups sections into chapters")
    effective_date: str = Field(..., description="ISO date on which the edition became effective")
    adoption_status: str = Field(..., description="published or draft")
    source_url: Optional[str] = Field(default=None, description="Official free-access or portal URL")
    local_amendments: bool = Field(default=False, description="True only for the Travis County document")


class Chapter(BaseModel):
    """Groups sections within a chaptered document; UL 827 has no chapters."""

    id: str = Field(..., description="Primary key, e.g. ch_nfpa72_26")
    document_id: str = Field(..., description="Foreign key to Document.id")
    number: str = Field(..., description="Chapter number as text")
    title: str = Field(..., description="Chapter title")
    ordinal: int = Field(..., ge=0, description="Sort position of the chapter within its document")


class Section(BaseModel):
    """Atomic searchable provision of code text; the object users read, annotate, and map."""

    id: str = Field(..., description="Primary key, e.g. sec_nfpa72_26_2_3")
    document_id: str = Field(..., description="Foreign key to Document.id")
    chapter_id: Optional[str] = Field(default=None, description="Foreign key to Chapter.id; null for flat clauses")
    section_number: str = Field(..., description="Section number, unique per document")
    title: str = Field(..., description="Section heading")
    body: str = Field(default="", description="Verbatim or sourced-fragment code text")
    is_amendment: bool = Field(default=False, description="True for Travis County local amendment sections")
    amendment_of: Optional[str] = Field(default=None, description="Base IFC section number when is_amendment is true")
    adoption_status: str = Field(default="published", description="published, reserved, informative, or superseded")
    keywords: List[str] = Field(default=[], description="Search-boost terms")


class Annotation(BaseModel):
    """User-authored note pinned to a code section."""

    id: str = Field(..., description="Primary key, e.g. ann_001")
    section_id: str = Field(..., description="Immutable foreign key to Section.id")
    author: str = Field(default="workspace", description="Annotation author")
    title: Optional[str] = Field(default=None, description="Annotation title")
    body: str = Field(..., description="Non-empty annotation body")
    tags: List[str] = Field(default=[], description="Free-form annotation tags")
    pinned: bool = Field(default=False, description="Whether the annotation is pinned")
    created_at: str = Field(..., description="ISO timestamp set at creation and immutable")
    updated_at: str = Field(..., description="ISO timestamp updated on every edit")


class DeviceType(BaseModel):
    """Catalog of IoT fire-detection device types evaluated against code sections."""

    id: str = Field(..., description="Primary key, e.g. dev_control_unit")
    name: str = Field(..., description="Human-readable device name")
    category: str = Field(..., description="Device category enum value")
    iot_capabilities: List[str] = Field(default=[], description="IoT features")
    description: Optional[str] = Field(default=None, description="Optional device description")


class ComplianceMap(BaseModel):
    """Core device-to-section mapping that feeds compliance gap analysis."""

    id: str = Field(..., description="Primary key, e.g. map_014")
    device_type_id: str = Field(..., description="Foreign key to DeviceType.id; unique with section_id")
    section_id: str = Field(..., description="Foreign key to Section.id; unique with device_type_id")
    layer: str = Field(default="detection", description="detection, off_premises_signaling, or supervising_station")
    requirement_type: str = Field(default="mandatory", description="mandatory or recommended")
    status: str = Field(default="draft", description="draft, in_review, compliant, non_compliant, or not_applicable")
    rationale: Optional[str] = Field(default=None, description="Required when status is not_applicable")
    evidence: Optional[str] = Field(default=None, description="Required when status is compliant")
    created_at: str = Field(..., description="ISO timestamp of creation")
    updated_at: str = Field(..., description="ISO timestamp of last update")


class CrossReference(BaseModel):
    """Curated read-only regulatory link between sections."""

    id: str = Field(..., description="Primary key, e.g. xref_001")
    source_section_id: str = Field(..., description="Foreign key to Section.id")
    target_section_id: str = Field(..., description="Foreign key to Section.id")
    relation: str = Field(..., description="mandates, referenced_by, adopts, implements, or related")


class PathwayClass(BaseModel):
    """Lookup row for an NFPA 72 pathway class."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(..., description="Primary key")
    class_: str = Field(..., alias="class", description="A, B, C, D, E, or X")
    title: str = Field(..., description="Pathway class title")
    redundancy: str = Field(..., description="Redundancy and survivability behavior")
    supervision: str = Field(..., description="Supervision requirement")
    fault_annunciation: str = Field(..., description="Fault annunciation behavior")
    typical_use: str = Field(..., description="Typical applications")
    section_id: str = Field(..., description="Source NFPA 72 Chapter 12 section id")


class TransmissionTechnology(BaseModel):
    """Seeded internal lookup for supervising-station transmission media."""

    id: str = Field(..., description="Primary key")
    code: str = Field(..., description="DACT, DACR, IP, CELLULAR, or RADIO")
    name: str = Field(..., description="Transmission technology name")
    description: str = Field(..., description="Technical description")
    pathway_class_default: str = Field(default="C", description="Default pathway class, usually C")
    section_refs: List[str] = Field(default=[], description="NFPA 72 section numbers referencing the technology")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

def _seed_documents() -> Dict[str, Document]:
    return {
        "doc_nfpa72_2022": Document(
            id="doc_nfpa72_2022",
            code_key="nfpa_72",
            title="National Fire Alarm and Signaling Code",
            edition="2022",
            publisher="NFPA",
            has_chapters=True,
            effective_date="2022-01-01",
            adoption_status="published",
            source_url="https://www.nfpa.org/codes-and-standards",
            local_amendments=False,
        ),
        "doc_ul827_9ed": Document(
            id="doc_ul827_9ed",
            code_key="ul_827",
            title="UL 827 Central-Station Alarm Services",
            edition="9th Edition (2022), rev. May 14, 2025",
            publisher="UL Standards & Engagement",
            has_chapters=False,
            effective_date="2025-05-14",
            adoption_status="published",
            source_url="https://standardscatalog.ul.com/",
            local_amendments=False,
        ),
        "doc_traviscounty_firecode": Document(
            id="doc_traviscounty_firecode",
            code_key="travis_county_fire_code",
            title="Travis County Fire Code (IFC + local amendments)",
            edition="2021 (IFC + local amendments)",
            publisher="Travis County (Commissioners Court)",
            has_chapters=True,
            effective_date="2021-01-01",
            adoption_status="published",
            source_url="https://library.municode.com/tx/travis_county",
            local_amendments=True,
        ),
    }


def _seed_chapters() -> Dict[str, Chapter]:
    nfpa = [
        ("ch_nfpa72_7", "7", "Documentation", 7),
        ("ch_nfpa72_10", "10", "Fundamentals", 10),
        ("ch_nfpa72_12", "12", "Circuits and Pathways", 12),
        ("ch_nfpa72_14", "14", "Inspection, Testing, and Maintenance", 14),
        ("ch_nfpa72_17", "17", "Initiating Devices", 17),
        ("ch_nfpa72_18", "18", "Notification Appliances", 18),
        ("ch_nfpa72_23", "23", "Protected Premises Fire Alarm and Signaling Systems", 23),
        ("ch_nfpa72_24", "24", "Emergency Communications Systems", 24),
        ("ch_nfpa72_26", "26", "Supervising Station Alarm Systems", 26),
        ("ch_nfpa72_27", "27", "Public Emergency Alarm Reporting Systems", 27),
        ("ch_nfpa72_29", "29", "Single- and Multiple-Station Alarms and Household Fire Alarm Systems", 29),
    ]
    travis = [
        ("ch_travis_1", "1", "Administration and Enforcement", 1),
        ("ch_travis_9", "9", "Fire Protection Systems", 9),
    ]
    result = {}
    for cid, num, title, ordinal in nfpa:
        result[cid] = Chapter(id=cid, document_id="doc_nfpa72_2022", number=num, title=title, ordinal=ordinal)
    for cid, num, title, ordinal in travis:
        result[cid] = Chapter(id=cid, document_id="doc_traviscounty_firecode", number=num, title=title, ordinal=ordinal)
    return result


def _s(sid, doc, chapter, num, title, body, status="published", is_amendment=False,
       amendment_of=None, keywords=None):
    return Section(
        id=sid,
        document_id=doc,
        chapter_id=chapter,
        section_number=num,
        title=title,
        body=body,
        is_amendment=is_amendment,
        amendment_of=amendment_of,
        adoption_status=status,
        keywords=keywords or [],
    )


def _seed_sections() -> Dict[str, Section]:
    rows = [
        # NFPA 72 (2022)
        _s("sec_nfpa72_7_2", "doc_nfpa72_2022", "ch_nfpa72_7", "7.2", "Documentation",
           "Records required by this Code shall be retained in accordance with Chapter 7. (sourced fragment)",
           keywords=["documentation", "records"]),
        _s("sec_nfpa72_10_4_1", "doc_nfpa72_2022", "ch_nfpa72_10", "10.4.1", "Signal Initiation",
           "Where a fire alarm system is required, the system shall be designed to initiate an alarm signal upon the detection of a fire. (sourced fragment)",
           keywords=["signal initiation", "detection"]),
        _s("sec_nfpa72_12_3_1", "doc_nfpa72_2022", "ch_nfpa72_12", "12.3.1", "Pathway Classification",
           "Pathways shall be designated as Class A, Class B, Class C, Class D, Class E, or Class X in accordance with 12.3.2 through 12.3.7. (sourced fragment)",
           keywords=["pathway", "classification"]),
        _s("sec_nfpa72_12_3_2", "doc_nfpa72_2022", "ch_nfpa72_12", "12.3.2", "Class A",
           "A Class A pathway shall be a pathway that is redundant and that continues to operate with a single open or ground fault. (sourced fragment)",
           keywords=["pathway", "class A", "redundant"]),
        _s("sec_nfpa72_12_3_3", "doc_nfpa72_2022", "ch_nfpa72_12", "12.3.3", "Class B",
           "A Class B pathway shall be a pathway that is not redundant but is monitored for integrity. (sourced fragment)",
           keywords=["pathway", "class B"]),
        _s("sec_nfpa72_12_3_4", "doc_nfpa72_2022", "ch_nfpa72_12", "12.3.4", "Class C",
           "A Class C pathway shall be a pathway that is monitored for integrity of the communications link and that does not provide end-to-end supervision of the pathway conductors. (sourced fragment)",
           keywords=["pathway", "class C", "communications", "off-premises"]),
        _s("sec_nfpa72_12_3_5", "doc_nfpa72_2022", "ch_nfpa72_12", "12.3.5", "Class D",
           "A Class D pathway shall be a pathway that is not monitored and is limited to short interconnection paths within equipment rooms. (sourced fragment)",
           keywords=["pathway", "class D"]),
        _s("sec_nfpa72_12_3_6", "doc_nfpa72_2022", "ch_nfpa72_12", "12.3.6", "Class E",
           "A Class E pathway shall be a pathway that is not monitored and where a fault does not impair the required operation of the system. (sourced fragment)",
           keywords=["pathway", "class E"]),
        _s("sec_nfpa72_12_3_7", "doc_nfpa72_2022", "ch_nfpa72_12", "12.3.7", "Class X",
           "A Class X pathway shall be a pathway that is survivable and that continues to operate during and after a fire exposure for a defined period. (sourced fragment)",
           keywords=["pathway", "class X", "survivable"]),
        _s("sec_nfpa72_14_2_3", "doc_nfpa72_2022", "ch_nfpa72_14", "14.2.3", "Inspection, Testing, and Maintenance",
           "Inspection, testing, and maintenance of fire alarm systems shall be performed in accordance with Chapter 14. (sourced fragment)",
           keywords=["inspection", "testing", "maintenance"]),
        _s("sec_nfpa72_17_4_1", "doc_nfpa72_2022", "ch_nfpa72_17", "17.4.1", "Spot-Type Smoke Detectors",
           "Spot-type smoke detectors shall be installed in accordance with their listing and the requirements of Chapter 17. (sourced fragment)",
           keywords=["smoke detector", "spot-type"]),
        _s("sec_nfpa72_18_4_1", "doc_nfpa72_2022", "ch_nfpa72_18", "18.4.1", "Audible Notification Appliances",
           "Audible notification appliances shall be installed so that the required audible signals are clearly received. (sourced fragment)",
           keywords=["notification", "audible"]),
        _s("sec_nfpa72_23_8_1", "doc_nfpa72_2022", "ch_nfpa72_23", "23.8.1", "Monitoring",
           "Protected premises fire alarm systems required to be monitored shall be monitored in accordance with Chapter 26. (sourced fragment)",
           keywords=["monitoring", "protected premises"]),
        _s("sec_nfpa72_24_3_1", "doc_nfpa72_2022", "ch_nfpa72_24", "24.3.1", "Emergency Communications Systems",
           "Emergency communications systems shall be designed and installed in accordance with Chapter 24. (sourced fragment)",
           keywords=["emergency communications"]),
        _s("sec_nfpa72_26_2_1", "doc_nfpa72_2022", "ch_nfpa72_26", "26.2.1*", "Signaling Requirements",
           "The requirements of Chapter 26 shall apply to the transmission of alarm, supervisory, and trouble signals to supervising stations. (sourced fragment)",
           keywords=["signaling", "supervising station", "transmission"]),
        _s("sec_nfpa72_26_2_2", "doc_nfpa72_2022", "ch_nfpa72_26", "26.2.2*", "Signal Verification",
           "The total time from the occurrence of an alarm condition to verification of the alarm signal shall not exceed 90 seconds. (sourced fragment)",
           keywords=["verification", "90 seconds"]),
        _s("sec_nfpa72_26_2_3", "doc_nfpa72_2022", "ch_nfpa72_26", "26.2.3*", "Transmission of Alarm, Supervisory, and Trouble Signals",
           "The total time from the occurrence of an alarm condition to the receipt of the alarm signal at the supervising station shall not exceed 90 seconds. (sourced fragment)",
           keywords=["transmission", "90 seconds", "supervising station"]),
        _s("sec_nfpa72_26_3_1", "doc_nfpa72_2022", "ch_nfpa72_26", "26.3.1*", "Central Station Service",
           "Central station service shall be provided by a listed central station. (sourced fragment)",
           keywords=["central station", "listed"]),
        _s("sec_nfpa72_26_3_2", "doc_nfpa72_2022", "ch_nfpa72_26", "26.3.2*", "Central Station Service Scope",
           "The scope of central station service shall include the acceptance and processing of alarm, supervisory, and trouble signals. (sourced fragment)",
           keywords=["central station", "scope"]),
        _s("sec_nfpa72_26_4_1", "doc_nfpa72_2022", "ch_nfpa72_26", "26.4.1*", "Remote Supervising Station Service",
           "Remote supervising station service shall comply with the requirements of Chapter 26. (sourced fragment)",
           keywords=["remote supervising station"]),
        _s("sec_nfpa72_26_5_1", "doc_nfpa72_2022", "ch_nfpa72_26", "26.5.1*", "Proprietary Supervising Station Service",
           "Proprietary supervising station service shall comply with the requirements of Chapter 26. (sourced fragment)",
           keywords=["proprietary supervising station"]),
        _s("sec_nfpa72_27_2", "doc_nfpa72_2022", "ch_nfpa72_27", "27.2", "Emergency Alarm Reporting",
           "Public emergency alarm reporting systems shall comply with the requirements of Chapter 27. (sourced fragment)",
           keywords=["public emergency alarm", "reporting"]),
        _s("sec_nfpa72_29_2", "doc_nfpa72_2022", "ch_nfpa72_29", "29.2", "Single- and Multiple-Station Alarms",
           "Single- and multiple-station alarms and household fire alarm systems shall comply with the requirements of Chapter 29. (sourced fragment)",
           keywords=["single-station", "multiple-station"]),
        # UL 827 (9th Ed.) flat clauses
        _s("sec_ul827_1_1", "doc_ul827_9ed", None, "1.1", "Scope — Central-Station Fire-Alarm Service",
           "These requirements cover central-station fire-alarm services that provide watchman, fire alarm, or supervisory service. (sourced fragment)",
           keywords=["scope", "central station", "fire-alarm service"]),
        _s("sec_ul827_1_2", "doc_ul827_9ed", None, "1.2", "Purpose",
           "The purpose of these requirements is to provide a means for the evaluation of central-station fire-alarm service. (sourced fragment)",
           keywords=["purpose"]),
        _s("sec_ul827_2_1", "doc_ul827_9ed", None, "2.1", "General (Application)",
           "The requirements in this standard apply to central-station service providers seeking listing. (sourced fragment)",
           keywords=["general", "application"]),
        _s("sec_ul827_3_1", "doc_ul827_9ed", None, "3.1", "Central Station Facility Requirements",
           "The central station facility shall be constructed and protected in accordance with the requirements of this standard. (sourced fragment)",
           keywords=["facility"]),
        _s("sec_ul827_4_1", "doc_ul827_9ed", None, "4.1", "Signal Receiving Equipment",
           "Signal receiving equipment shall be listed for the purpose and arranged to receive alarm, supervisory, and trouble signals. (sourced fragment)",
           keywords=["signal receiving"]),
        _s("sec_ul827_5_1", "doc_ul827_9ed", None, "5.1", "Operators & Staffing",
           "The central station shall be staffed by operators as required by this standard. (sourced fragment)",
           keywords=["operators", "staffing"]),
        _s("sec_ul827_6_1", "doc_ul827_9ed", None, "6.1", "Alarm Signal Retransmission",
           "Alarm signals shall be retransmitted to the appropriate public fire service communications center. (sourced fragment)",
           keywords=["retransmission"]),
        _s("sec_ul827_7_1", "doc_ul827_9ed", None, "7.1", "Records & Logs",
           "Records of alarms and service shall be maintained as required by this standard. (sourced fragment)",
           keywords=["records", "logs"]),
        _s("sec_ul827_8_1", "doc_ul827_9ed", None, "8.1", "Power Supply & Backup",
           "The central station shall be provided with a primary and standby power supply. (sourced fragment)",
           keywords=["power supply", "backup"]),
        _s("sec_ul827_9_1", "doc_ul827_9ed", None, "9.1", "Communication Means (redundant transmission paths)",
           "The central station shall be provided with redundant means of communication. (sourced fragment)",
           keywords=["communication", "redundant"]),
        _s("sec_ul827_10_1", "doc_ul827_9ed", None, "10.1", "Inspection & Testing of Equipment",
           "Central station equipment shall be inspected and tested in accordance with this standard. (sourced fragment)",
           keywords=["inspection", "testing"]),
        _s("sec_ul827_11_1", "doc_ul827_9ed", None, "11.1", "Listed Equipment (UL 864 etc.)",
           "Equipment used in central station service shall be listed for the purpose. (sourced fragment)",
           keywords=["listed equipment", "UL 864"]),
        # Travis County Fire Code (IFC + local amendments)
        _s("sec_travis_901_7", "doc_traviscounty_firecode", "ch_travis_9", "901.7", "Systems Out of Service / Impairment",
           "Where a required fire protection system is out of service, the fire code official shall be notified and the system shall be returned to service as soon as possible. (sourced fragment from IFC 901.7)",
           status="superseded", keywords=["impairment", "out of service"]),
        _s("sec_travis_901_7_am", "doc_traviscounty_firecode", "ch_travis_9", "901.7A", "Systems Out of Service / Impairment (Local Amendment)",
           "Local amendment text: In Travis County, an impairment coordinator shall be designated and the Travis County Fire Marshal shall be notified immediately when a required fire protection system is out of service. (local amendment — transcribe verbatim from Municode)",
           is_amendment=True, amendment_of="901.7", keywords=["impairment", "local amendment"]),
        _s("sec_travis_907_2", "doc_traviscounty_firecode", "ch_travis_9", "907.2", "Where Required",
           "Automatic fire alarm systems shall be installed where required by the building code or this code. (sourced fragment from IFC 907.2)",
           status="superseded", keywords=["where required", "automatic fire alarm"]),
        _s("sec_travis_907_2_am", "doc_traviscounty_firecode", "ch_travis_9", "907.2A", "Where Required (Local Amendment)",
           "Local amendment text: In Travis County, automatic fire alarm systems shall also be installed in buildings containing residential occupancies as specified by the Travis County Fire Marshal. (local amendment — transcribe verbatim from Municode)",
           is_amendment=True, amendment_of="907.2", keywords=["where required", "local amendment"]),
        _s("sec_travis_907_6_5", "doc_traviscounty_firecode", "ch_travis_9", "907.6.5", "Monitoring",
           "Where required by the building code or this code, automatic fire alarm systems shall be monitored by an approved supervising station in accordance with NFPA 72.",
           keywords=["monitoring", "supervising station", "NFPA 72"]),
    ]
    return {sec.id: sec for sec in rows}


def _seed_device_types() -> Dict[str, DeviceType]:
    rows = [
        ("dev_control_unit", "Networked Fire Alarm Control Unit", "control_unit",
         ["networked", "remote_accessible", "cellular_backup"], None),
        ("dev_wireless", "Wireless Initiating Device (mesh)", "wireless_initiating_device",
         ["wireless_mesh", "battery_monitored"], None),
        ("dev_spot_smoke", "Spot-Type Photoelectric Smoke Detector", "smoke_detector",
         ["networked", "self_test"], None),
        ("dev_heat", "Rate-of-Rise Heat Detector", "heat_detector", ["networked"], None),
        ("dev_duct_smoke", "Duct Smoke Detector", "duct_detector",
         ["networked", "remote_accessible"], None),
        ("dev_aspirating", "Air-Sampling Smoke Detector", "air_sampling_detector",
         ["networked", "remote_accessible"], None),
        ("dev_flame", "Multi-Spectrum Flame Detector", "flame_detector", ["networked"], None),
        ("dev_fire_gas", "CO/Fire-Gas Detector", "fire_gas_detector", ["networked"], None),
        ("dev_pull", "Manual Pull Station", "manual_pull_station", ["networked"], None),
        ("dev_waterflow", "Waterflow Switch", "waterflow_switch", ["networked"], None),
        ("dev_valve", "Valve Supervision Switch", "valve_supervision_switch", ["networked"], None),
        ("dev_dact", "Digital Alarm Communicator Transmitter", "off_premises_transmitter",
         ["cellular_backup", "networked"], None),
        ("dev_ip_transmitter", "IP Alarm Transmitter", "off_premises_transmitter",
         ["networked", "remote_accessible"], None),
        ("dev_horn_strobe", "Horn/Strobe Notification Appliance", "notification_appliance",
         ["networked"], None),
    ]
    return {
        did: DeviceType(id=did, name=name, category=cat, iot_capabilities=caps, description=desc)
        for did, name, cat, caps, desc in rows
    }


def _seed_cross_references() -> Dict[str, CrossReference]:
    rows = [
        ("xref_001", "sec_travis_907_6_5", "sec_nfpa72_26_2_3", "mandates"),
        ("xref_002", "sec_travis_907_6_5", "sec_nfpa72_26_3_2", "mandates"),
        ("xref_003", "sec_nfpa72_26_3_2", "sec_ul827_1_1", "implements"),
        ("xref_004", "sec_nfpa72_26_2_3", "sec_nfpa72_12_3_4", "related"),
        ("xref_005", "sec_ul827_1_1", "sec_travis_907_6_5", "referenced_by"),
        ("xref_006", "sec_travis_907_6_5", "sec_ul827_1_1", "implements"),
    ]
    return {
        xid: CrossReference(id=xid, source_section_id=src, target_section_id=tgt, relation=rel)
        for xid, src, tgt, rel in rows
    }


def _seed_pathway_classes() -> Dict[str, PathwayClass]:
    rows = [
        ("pc_a", "A", "Redundant", "yes", "end-to-end", "yes",
         "Critical SLC/NAC loops", "sec_nfpa72_12_3_2"),
        ("pc_b", "B", "Non-redundant, supervised", "no", "end-to-end", "yes (trouble)",
         "Standard initiating/NAC circuits", "sec_nfpa72_12_3_3"),
        ("pc_c", "C", "Communications-monitored", "no", "link integrity only", "loss of link",
         "Off-premises transmission (DACT, IP, cellular)", "sec_nfpa72_12_3_4"),
        ("pc_d", "D", "Unsupervised (limited)", "no", "none", "none",
         "Short equipment-room paths", "sec_nfpa72_12_3_5"),
        ("pc_e", "E", "Unsupervised", "no", "none", "none",
         "Non-critical links", "sec_nfpa72_12_3_6"),
        ("pc_x", "X", "Survivable", "survives fire exposure", "continued operation", "yes",
         "ECS risers, voice evacuation circuits", "sec_nfpa72_12_3_7"),
    ]
    return {
        pid: PathwayClass(
            id=pid, class_=cls, title=title, redundancy=red, supervision=sup,
            fault_annunciation=fault, typical_use=use, section_id=sid,
        )
        for pid, cls, title, red, sup, fault, use, sid in rows
    }


def _seed_transmission_technologies() -> Dict[str, TransmissionTechnology]:
    rows = [
        ("tt_dact", "DACT", "Digital Alarm Communicator Transmitter",
         "A transmitter that sends alarm, supervisory, and trouble signals over the public switched telephone network.", "C",
         ["26.2.1*", "26.2.3*"]),
        ("tt_dacr", "DACR", "Digital Alarm Communicator Receiver",
         "A receiver that accepts digital alarm communicator transmissions at a supervising station.", "C",
         ["26.2.1*", "26.2.3*"]),
        ("tt_ip", "IP", "Internet Protocol (Network) Transmission",
         "Transmission of alarm signals over an IP-based network path.", "C",
         ["26.2.1*", "26.2.3*"]),
        ("tt_cellular", "CELLULAR", "Cellular Telephone Transmission",
         "Transmission of alarm signals over a cellular telephone network.", "C",
         ["26.2.1*", "26.2.3*"]),
        ("tt_radio", "RADIO", "One-Way/Two-Way Radio Transmission",
         "Transmission of alarm signals over one-way or two-way radio links.", "C",
         ["26.2.1*", "26.2.3*"]),
    ]
    return {
        tid: TransmissionTechnology(id=tid, code=code, name=name, description=desc,
                                    pathway_class_default=cls, section_refs=refs)
        for tid, code, name, desc, cls, refs in rows
    }


# ---------------------------------------------------------------------------
# Main model
# ---------------------------------------------------------------------------

class FireCodeReferenceScenario(BaseModel):
    """Top-level scenario model holding the full fire-code reference state."""

    current_time: str = Field(default="2026-01-15T00:00:00Z", description="Current time as an ISO-8601 string")
    map_counter: int = Field(default=0, ge=0, description="Deterministic counter for compliance map ids")
    ann_counter: int = Field(default=0, ge=0, description="Deterministic counter for annotation ids")
    documents: Dict[str, Document] = Field(default_factory=_seed_documents, description="Seeded documents keyed by id")
    chapters: Dict[str, Chapter] = Field(default_factory=_seed_chapters, description="Seeded chapters keyed by id")
    sections: Dict[str, Section] = Field(default_factory=_seed_sections, description="Seeded sections keyed by id")
    annotations: Dict[str, Annotation] = Field(default_factory=dict, description="User annotations keyed by id")
    device_types: Dict[str, DeviceType] = Field(default_factory=_seed_device_types, description="Seeded device catalog keyed by id")
    compliance_maps: Dict[str, ComplianceMap] = Field(default_factory=dict, description="Compliance maps keyed by id")
    cross_references: Dict[str, CrossReference] = Field(default_factory=_seed_cross_references, description="Seeded cross references keyed by id")
    pathway_classes: Dict[str, PathwayClass] = Field(default_factory=_seed_pathway_classes, description="Seeded pathway-class lookup keyed by id")
    transmission_technologies: Dict[str, TransmissionTechnology] = Field(default_factory=_seed_transmission_technologies, description="Seeded transmission-technology lookup keyed by id")


DATABASE_SCHEMA = [
    Document,
    Chapter,
    Section,
    Annotation,
    DeviceType,
    ComplianceMap,
    CrossReference,
    PathwayClass,
    TransmissionTechnology,
    FireCodeReferenceScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class FireCodeReference:
    """Read-only fire code corpus plus a compliance gap-analysis workspace."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FireCodeReferenceScenario(**config)

    # -- helpers ------------------------------------------------------------

    def _natural_key(self, text: str):
        parts = re.split(r"(\d+)", text)
        key = []
        for part in parts:
            if part.isdigit():
                key.append((1, int(part)))
            elif part:
                key.append((0, part))
        return tuple(key)

    def _section_sort_key(self, section):
        return (self._natural_key(section.section_number), section.id)

    def _document_title(self, document_id: str) -> str:
        doc = self.config.documents.get(document_id)
        if doc is None:
            return ""
        if doc.code_key == "nfpa_72":
            return f"{doc.title} ({doc.edition})"
        if doc.code_key == "ul_827":
            return f"{doc.title} (9th Ed.)"
        return f"{doc.title} ({doc.edition})"

    def _advance_time(self):
        dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
        dt += timedelta(minutes=10)
        self.config.current_time = dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _amendment_for(self, base_section):
        for s in self.config.sections.values():
            if s.is_amendment and s.amendment_of == base_section.section_number \
                    and s.document_id == base_section.document_id:
                return s
        return None

    def _section_detail(self, section) -> dict:
        chapter = None
        if section.chapter_id is not None:
            ch = self.config.chapters.get(section.chapter_id)
            if ch is not None:
                chapter = f"{ch.number} {ch.title}"
        outbound = []
        for xref in self.config.cross_references.values():
            if xref.source_section_id == section.id:
                target = self.config.sections.get(xref.target_section_id)
                if target is None:
                    continue
                outbound.append({
                    "relation": xref.relation,
                    "target_section_id": target.id,
                    "section_number": target.section_number,
                    "title": target.title,
                })
        inbound = []
        for xref in self.config.cross_references.values():
            if xref.target_section_id == section.id:
                source = self.config.sections.get(xref.source_section_id)
                if source is None:
                    continue
                inbound.append({
                    "relation": xref.relation,
                    "source_section_id": source.id,
                    "section_number": source.section_number,
                    "title": source.title,
                })
        outbound.sort(key=lambda r: (_RELATION_ORDER.get(r["relation"], 99), r["target_section_id"]))
        inbound.sort(key=lambda r: (_RELATION_ORDER.get(r["relation"], 99), r["source_section_id"]))
        annotation_count = sum(1 for a in self.config.annotations.values() if a.section_id == section.id)
        return {
            "section": {
                "id": section.id,
                "document_id": section.document_id,
                "chapter": chapter,
                "section_number": section.section_number,
                "title": section.title,
                "body": section.body,
                "keywords": list(section.keywords),
                "adoption_status": section.adoption_status,
                "is_amendment": section.is_amendment,
            },
            "cross_references": outbound + inbound,
            "annotation_count": annotation_count,
        }

    def _map_dict(self, cm) -> dict:
        return {
            "id": cm.id,
            "device_type_id": cm.device_type_id,
            "section_id": cm.section_id,
            "layer": cm.layer,
            "requirement_type": cm.requirement_type,
            "status": cm.status,
            "rationale": cm.rationale,
            "evidence": cm.evidence,
            "created_at": cm.created_at,
            "updated_at": cm.updated_at,
        }

    def _annotation_dict(self, ann) -> dict:
        return {
            "id": ann.id,
            "section_id": ann.section_id,
            "author": ann.author,
            "title": ann.title,
            "body": ann.body,
            "tags": list(ann.tags),
            "pinned": ann.pinned,
            "created_at": ann.created_at,
            "updated_at": ann.updated_at,
        }

    def _parse_query(self, query: str) -> List[str]:
        terms = []
        for m in re.finditer(r'"([^"]*)"', query):
            phrase = m.group(1).strip()
            if phrase:
                terms.append(phrase)
        remaining = re.sub(r'"[^"]*"', " ", query)
        for token in remaining.split():
            terms.append(token)
        return terms

    def _score_section(self, section, terms):
        title = section.title.lower()
        body = section.body.lower()
        total = 0
        matched = None
        for term in terms:
            t = term.lower()
            found = False
            if t in title:
                total += 3
                found = True
            if t in body:
                total += 1
                found = True
            if found and matched is None:
                matched = term
        return total, matched

    def _make_snippet(self, section, term: str) -> str:
        text = section.body if section.body else section.title
        lower = text.lower()
        t = term.lower() if term else ""
        idx = lower.find(t)
        if idx == -1:
            idx = 0
            t = ""
        start = max(0, idx - 30)
        end = min(len(text), idx + len(t) + 30)
        prefix = "..." if start > 0 else ""
        suffix = "..." if end < len(text) else ""
        return prefix + text[start:end].strip() + suffix

    def _seed_relevant_layers(self, category: str):
        if category == "control_unit":
            return {"off_premises_signaling", "supervising_station"}
        if category == "wireless_initiating_device":
            return {"detection"}
        if category == "off_premises_transmitter":
            return {"off_premises_signaling"}
        return set()

    def _device_summary(self, dev, maps, include_seed_layers: bool) -> dict:
        layer_counts = {}
        for m in maps:
            layer_counts.setdefault(m.layer, []).append(m.status)
        layers_to_show = set(layer_counts.keys())
        if include_seed_layers:
            layers_to_show |= self._seed_relevant_layers(dev.category)
        summary = {}
        for lay in LAYER_ORDER:
            if lay not in layers_to_show:
                continue
            statuses = layer_counts.get(lay, [])
            entry = {"total": len(statuses)}
            for st in STATUS_ORDER:
                cnt = statuses.count(st)
                if cnt > 0:
                    entry[st] = cnt
            summary[lay] = entry
        return summary

    def _device_gaps(self, dev, all_maps, filtered_maps) -> List[dict]:
        gaps = []
        if dev.category == "control_unit":
            ok = any(
                m.requirement_type == "mandatory"
                and m.section_id in SECTION26_2_TRANSMISSION
                and m.layer in ("off_premises_signaling", "supervising_station")
                for m in all_maps
            )
            if not ok:
                gaps.append({
                    "layer": "off_premises_signaling",
                    "section_number": "26.2.3*",
                    "issue": "control_unit not mapped to NFPA 72 §26.2 transmission requirements (mandatory)",
                })
        if dev.category == "wireless_initiating_device":
            ok = any(
                m.requirement_type == "mandatory"
                and m.section_id in CHAPTER12_PATHWAY_CLASS
                and m.layer == "detection"
                for m in all_maps
            )
            if not ok:
                gaps.append({
                    "layer": "detection",
                    "section_number": "12.3.x",
                    "issue": "wireless_initiating_device not mapped to Chapter 12 pathway class (mandatory)",
                })
        if dev.category == "off_premises_transmitter":
            ok = any(
                m.section_id in SECTION26_2_TRANSMISSION
                and m.layer == "off_premises_signaling"
                for m in all_maps
            )
            if not ok:
                gaps.append({
                    "layer": "off_premises_signaling",
                    "section_number": "26.2.3*",
                    "issue": "off_premises_transmitter not mapped to NFPA 72 §26.2 transmission requirements (off_premises_signaling)",
                })
        status_gaps = []
        for m in sorted(filtered_maps, key=lambda m: (self._natural_key(self.config.sections[m.section_id].section_number), m.id)):
            if m.requirement_type == "mandatory" and m.status in ("draft", "non_compliant"):
                sec = self.config.sections[m.section_id]
                status_gaps.append({
                    "layer": m.layer,
                    "section_number": sec.section_number,
                    "issue": f"mandatory map to {sec.section_number} is {m.status}",
                })
        gaps.extend(status_gaps)
        return gaps

    # -- tools --------------------------------------------------------------

    @tool
    def list_documents(self, adoption_status: Optional[str] = None) -> dict:
        """List seeded code documents, optionally filtered by adoption status.

        Args:
            adoption_status: Optional filter, "published" or "draft".

        Returns:
            Dictionary with the matching document rows.
        """
        if adoption_status is not None and adoption_status not in VALID_ADOPTION_STATUSES:
            return {"error": "invalid_adoption_status", "message": "adoption_status must be null, published, or draft."}
        docs = [self.config.documents[did] for did in sorted(self.config.documents)]
        if adoption_status is not None:
            docs = [d for d in docs if d.adoption_status == adoption_status]
        return {"documents": [d.model_dump() for d in docs]}

    @tool
    def list_chapters(self, document_id: Optional[str] = None) -> dict:
        """List chapters of a document in ordinal order.

        Args:
            document_id: Document whose chapters should be listed.

        Returns:
            Dictionary with the document id and its chapters.
        """
        if document_id is None or document_id not in self.config.documents:
            return {"error": "document_not_found", "message": "The requested document was not found."}
        chapters = [c for c in self.config.chapters.values() if c.document_id == document_id]
        chapters.sort(key=lambda c: (c.ordinal, c.id))
        return {
            "document_id": document_id,
            "chapters": [{"id": c.id, "number": c.number, "title": c.title, "ordinal": c.ordinal} for c in chapters],
        }

    @tool
    def list_sections(self, document_id: Optional[str] = None, chapter_id: Optional[str] = None,
                      parent_section_number: Optional[str] = None, max_results: int = 50) -> dict:
        """List scoped section summaries for a document.

        Args:
            document_id: Document whose sections are listed.
            chapter_id: Optional chapter filter.
            parent_section_number: Optional dotted-prefix filter, e.g. 26.2.
            max_results: Maximum number of summary rows to return.

        Returns:
            Dictionary with the document id and matching section summaries.
        """
        if document_id is None or document_id not in self.config.documents:
            return {"error": "section_not_found", "message": "The requested section scope was not found."}
        if chapter_id is not None:
            ch = self.config.chapters.get(chapter_id)
            if ch is None or ch.document_id != document_id:
                return {"error": "section_not_found", "message": "The requested section scope was not found."}
        sections = [s for s in self.config.sections.values() if s.document_id == document_id]
        if chapter_id is not None:
            sections = [s for s in sections if s.chapter_id == chapter_id]
        if parent_section_number is not None:
            prefix = parent_section_number + "."
            sections = [s for s in sections if s.section_number.startswith(prefix)]
            if not sections:
                return {"error": "section_not_found", "message": "The requested section scope was not found."}
        sections.sort(key=self._section_sort_key)
        limit = max(0, int(max_results))
        sections = sections[:limit]
        return {
            "document_id": document_id,
            "sections": [
                {
                    "id": s.id,
                    "section_number": s.section_number,
                    "title": s.title,
                    "adoption_status": s.adoption_status,
                    "is_amendment": s.is_amendment,
                    "amendment_of": s.amendment_of,
                }
                for s in sections
            ],
        }

    @tool
    def get_section(self, document_id: Optional[str] = None, section_number: Optional[str] = None,
                    section_id: Optional[str] = None) -> dict:
        """Fetch a section's full text, cross-references, and annotation count.

        Args:
            document_id: Optional document disambiguator when section_number is provided.
            section_number: Section number, e.g. 26.2.3*.
            section_id: Section id, e.g. sec_nfpa72_26_2_3.

        Returns:
            Dictionary with the section, cross-references, and annotation count.
        """
        if section_id is not None:
            section = self.config.sections.get(section_id)
            if section is None:
                return {"error": "section_not_found", "message": "The requested section was not found."}
        elif section_number is not None:
            if document_id is not None:
                if document_id not in self.config.documents:
                    return {"error": "section_not_found", "message": "The requested section was not found."}
                matches = [s for s in self.config.sections.values()
                           if s.document_id == document_id and s.section_number == section_number]
            else:
                matches = [s for s in self.config.sections.values() if s.section_number == section_number]
            if not matches:
                return {"error": "section_not_found", "message": "The requested section was not found."}
            unique_docs = {s.document_id for s in matches}
            if len(unique_docs) > 1:
                return {"error": "ambiguous_section", "message": "Section number is ambiguous; provide document_id."}
            section = matches[0]
            amendment = self._amendment_for(section)
            if amendment is not None:
                section = amendment
        else:
            return {"error": "section_not_found", "message": "A section_id or (document_id, section_number) is required."}
        return self._section_detail(section)

    @tool
    def search_codes(self, query: Optional[str] = None, document_ids: Optional[List[str]] = None,
                     chapter_ids: Optional[List[str]] = None, layer: Optional[str] = None,
                     max_results: int = 20) -> dict:
        """Full-text search across sections with optional layer filtering.

        Args:
            query: Full-text query; can include quoted phrases.
            document_ids: Optional document filter.
            chapter_ids: Optional chapter filter.
            layer: Optional layer filter.
            max_results: Maximum number of result rows.

        Returns:
            Dictionary with scored result rows and snippets.
        """
        if layer is not None and layer not in VALID_LAYERS:
            return {"error": "invalid_search_layer",
                    "message": "query must be non-empty and layer must be one of detection, off_premises_signaling, or supervising_station."}
        if query is None or not query.strip():
            return {"error": "invalid_search_layer",
                    "message": "query must be non-empty and layer must be one of detection, off_premises_signaling, or supervising_station."}
        terms = self._parse_query(query)
        if not terms:
            return {"error": "invalid_search_layer",
                    "message": "query must be non-empty and layer must be one of detection, off_premises_signaling, or supervising_station."}
        doc_ids = set(document_ids) if document_ids else set()
        chap_ids = set(chapter_ids) if chapter_ids else set()
        layer_section_ids = None
        if layer is not None:
            layer_section_ids = {m.section_id for m in self.config.compliance_maps.values() if m.layer == layer}
        results = []
        for sid in sorted(self.config.sections):
            sec = self.config.sections[sid]
            if doc_ids and sec.document_id not in doc_ids:
                continue
            if chap_ids and sec.chapter_id not in chap_ids:
                continue
            if layer_section_ids is not None and sec.id not in layer_section_ids:
                continue
            score, matched_term = self._score_section(sec, terms)
            if score <= 0:
                continue
            results.append({
                "section_id": sec.id,
                "section_number": sec.section_number,
                "title": sec.title,
                "document_id": sec.document_id,
                "document_title": self._document_title(sec.document_id),
                "score": float(score),
                "snippet": self._make_snippet(sec, matched_term),
            })
        results.sort(key=lambda r: (-r["score"], self._natural_key(r["section_number"]), r["section_id"]))
        limit = max(0, int(max_results))
        return {"query": query, "results": results[:limit]}

    @tool
    def get_cross_references(self, section_id: Optional[str] = None) -> dict:
        """Return curated outbound and inbound references for a section.

        Args:
            section_id: Section whose curated references should be returned.

        Returns:
            Dictionary with outbound and inbound reference rows.
        """
        if section_id is None or section_id not in self.config.sections:
            return {"error": "section_not_found", "message": "The requested section was not found."}
        outbound = []
        for xref in self.config.cross_references.values():
            if xref.source_section_id == section_id:
                target = self.config.sections.get(xref.target_section_id)
                if target is None:
                    continue
                outbound.append({
                    "relation": xref.relation,
                    "target_section_id": target.id,
                    "section_number": target.section_number,
                    "title": target.title,
                    "document_title": self._document_title(target.document_id),
                })
        inbound = []
        for xref in self.config.cross_references.values():
            if xref.target_section_id == section_id:
                source = self.config.sections.get(xref.source_section_id)
                if source is None:
                    continue
                inbound.append({
                    "relation": xref.relation,
                    "source_section_id": source.id,
                    "section_number": source.section_number,
                    "title": source.title,
                    "document_title": self._document_title(source.document_id),
                })
        outbound.sort(key=lambda r: (_RELATION_ORDER.get(r["relation"], 99), r["target_section_id"]))
        inbound.sort(key=lambda r: (_RELATION_ORDER.get(r["relation"], 99), r["source_section_id"]))
        return {"section_id": section_id, "outbound": outbound, "inbound": inbound}

    @tool
    def get_pathway_class_matrix(self) -> dict:
        """Return the six-row NFPA 72 pathway class matrix.

        Returns:
            Dictionary with the source citation and pathway class rows.
        """
        rows = []
        for pc in sorted(self.config.pathway_classes.values(), key=lambda p: (_CLASS_ORDER.get(p.class_, 99), p.id)):
            rows.append({
                "class": pc.class_,
                "title": pc.title,
                "redundancy": pc.redundancy,
                "supervision": pc.supervision,
                "fault_annunciation": pc.fault_annunciation,
                "typical_use": pc.typical_use,
                "section_id": pc.section_id,
            })
        return {"source": "NFPA 72 (2022), Chapter 12, Section 12.3", "pathway_classes": rows}

    @tool
    def list_transmission_technologies(self) -> dict:
        """Return the seeded supervising-station transmission technology lookup.

        Returns:
            Dictionary with the transmission technology rows.
        """
        rows = []
        for tt in sorted(self.config.transmission_technologies.values(), key=lambda t: (t.code, t.id)):
            rows.append({
                "id": tt.id,
                "code": tt.code,
                "name": tt.name,
                "description": tt.description,
                "pathway_class_default": tt.pathway_class_default,
                "section_refs": list(tt.section_refs),
            })
        return {"transmission_technologies": rows}

    @tool
    def list_device_types(self, category: Optional[str] = None) -> dict:
        """List the IoT device catalog, optionally filtered by category.

        Args:
            category: Optional category filter.

        Returns:
            Dictionary with matching device type rows.
        """
        if category is not None and category not in VALID_DEVICE_CATEGORIES:
            return {"error": "invalid_category", "message": "The category is not a valid DeviceType category."}
        devices = [self.config.device_types[did] for did in sorted(self.config.device_types)]
        if category is not None:
            devices = [d for d in devices if d.category == category]
        return {"device_types": [d.model_dump() for d in devices]}

    @tool
    def create_compliance_map(self, device_type_id: Optional[str] = None, section_id: Optional[str] = None,
                              layer: str = "detection", requirement_type: str = "mandatory",
                              status: str = "draft", rationale: Optional[str] = None,
                              evidence: Optional[str] = None) -> dict:
        """Create a device-to-section compliance mapping.

        Args:
            device_type_id: Device being mapped.
            section_id: Code section being mapped.
            layer: detection, off_premises_signaling, or supervising_station.
            requirement_type: mandatory or recommended.
            status: draft, in_review, compliant, non_compliant, or not_applicable.
            rationale: Required when status is not_applicable.
            evidence: Required when status is compliant.

        Returns:
            Dictionary with the created compliance map.
        """
        if device_type_id is None or device_type_id not in self.config.device_types:
            return {"error": "device_not_found", "message": "The requested device_type_id does not exist."}
        if section_id is None or section_id not in self.config.sections:
            return {"error": "section_not_found", "message": "The requested section was not found."}
        for m in self.config.compliance_maps.values():
            if m.device_type_id == device_type_id and m.section_id == section_id:
                return {"error": "conflict", "message": "A compliance map already exists for this device_type_id and section_id."}
        if layer not in VALID_LAYERS:
            return {"error": "validation_error", "message": "layer must be one of detection, off_premises_signaling, or supervising_station."}
        if requirement_type not in VALID_REQUIREMENT_TYPES:
            return {"error": "validation_error", "message": "requirement_type must be mandatory or recommended."}
        if status not in VALID_COMPLIANCE_STATUSES:
            return {"error": "validation_error", "message": "status must be one of draft, in_review, compliant, non_compliant, or not_applicable."}
        if status == "compliant" and not (evidence or "").strip():
            return {"error": "validation_error", "message": "status compliant requires non-empty evidence."}
        if status == "not_applicable" and not (rationale or "").strip():
            return {"error": "validation_error", "message": "status not_applicable requires non-empty rationale."}
        ts = self.config.current_time
        mid = f"map_{self.config.map_counter:03d}"
        self.config.map_counter += 1
        cm = ComplianceMap(
            id=mid,
            device_type_id=device_type_id,
            section_id=section_id,
            layer=layer,
            requirement_type=requirement_type,
            status=status,
            rationale=rationale,
            evidence=evidence,
            created_at=ts,
            updated_at=ts,
        )
        self.config.compliance_maps[mid] = cm
        self._advance_time()
        return {"compliance_map": self._map_dict(cm)}

    @tool
    def list_compliance_maps(self, device_type_id: Optional[str] = None, section_id: Optional[str] = None,
                             layer: Optional[str] = None, status: Optional[str] = None) -> dict:
        """List compliance maps with joined device and section summaries.

        Args:
            device_type_id: Optional device filter.
            section_id: Optional section filter.
            layer: Optional layer filter.
            status: Optional status filter.

        Returns:
            Dictionary with matching compliance map rows.
        """
        if device_type_id is not None and device_type_id not in self.config.device_types:
            return {"error": "device_not_found", "message": "The requested device_type_id does not exist."}
        if section_id is not None and section_id not in self.config.sections:
            return {"error": "section_not_found", "message": "The requested section was not found."}
        rows = []
        for mid in sorted(self.config.compliance_maps):
            m = self.config.compliance_maps[mid]
            if device_type_id is not None and m.device_type_id != device_type_id:
                continue
            if section_id is not None and m.section_id != section_id:
                continue
            if layer is not None and m.layer != layer:
                continue
            if status is not None and m.status != status:
                continue
            dev = self.config.device_types.get(m.device_type_id)
            sec = self.config.sections.get(m.section_id)
            row = self._map_dict(m)
            row["device"] = {"id": dev.id, "name": dev.name, "category": dev.category} if dev else None
            row["section"] = {"id": sec.id, "section_number": sec.section_number,
                              "title": sec.title, "document_id": sec.document_id} if sec else None
            rows.append(row)
        return {"compliance_maps": rows}

    @tool
    def update_compliance_map(self, compliance_map_id: Optional[str] = None, status: Optional[str] = None,
                              rationale: Optional[str] = None, evidence: Optional[str] = None,
                              layer: Optional[str] = None, requirement_type: Optional[str] = None) -> dict:
        """Update a compliance map through the enforced lifecycle.

        Args:
            compliance_map_id: Map to update.
            status: New status if a lifecycle transition is intended.
            rationale: New rationale; required for not_applicable.
            evidence: New evidence; required for compliant and compliant-to-non_compliant.
            layer: Optional new layer value.
            requirement_type: Optional new requirement_type value.

        Returns:
            Dictionary with the updated compliance map.
        """
        if compliance_map_id is None or compliance_map_id not in self.config.compliance_maps:
            return {"error": "map_not_found", "message": "The compliance map was not found."}
        cm = self.config.compliance_maps[compliance_map_id]
        new_status = cm.status if status is None else status
        if new_status not in VALID_COMPLIANCE_STATUSES:
            return {"error": "validation_error", "message": "status must be one of draft, in_review, compliant, non_compliant, or not_applicable."}
        if layer is not None and layer not in VALID_LAYERS:
            return {"error": "validation_error", "message": "layer must be one of detection, off_premises_signaling, or supervising_station."}
        if requirement_type is not None and requirement_type not in VALID_REQUIREMENT_TYPES:
            return {"error": "validation_error", "message": "requirement_type must be mandatory or recommended."}
        if status is not None and status != cm.status:
            allowed = False
            if status == "in_review":
                allowed = True
            elif cm.status == "in_review" and status == "compliant":
                allowed = True
            elif cm.status == "compliant" and status == "non_compliant":
                allowed = True
            elif status == "not_applicable":
                allowed = True
            if not allowed:
                return {"error": "invalid_transition", "message": "The requested status transition is not allowed by the compliance map lifecycle."}
        if new_status == "compliant":
            if evidence is not None and not evidence.strip():
                return {"error": "validation_error", "message": "status compliant requires non-empty evidence."}
            if evidence is None and not (cm.evidence or "").strip():
                return {"error": "validation_error", "message": "status compliant requires non-empty evidence."}
        if new_status == "not_applicable":
            if rationale is not None and not rationale.strip():
                return {"error": "validation_error", "message": "status not_applicable requires non-empty rationale."}
            if rationale is None and not (cm.rationale or "").strip():
                return {"error": "validation_error", "message": "status not_applicable requires non-empty rationale."}
        if cm.status == "compliant" and new_status == "non_compliant":
            if evidence is None or not evidence.strip():
                return {"error": "validation_error", "message": "compliant to non_compliant requires new non-empty evidence."}
        if status is not None:
            cm.status = status
        if rationale is not None:
            cm.rationale = rationale
        if evidence is not None:
            cm.evidence = evidence
        if layer is not None:
            cm.layer = layer
        if requirement_type is not None:
            cm.requirement_type = requirement_type
        cm.updated_at = self.config.current_time
        self._advance_time()
        return {"compliance_map": self._map_dict(cm)}

    @tool
    def create_annotation(self, section_id: Optional[str] = None, title: Optional[str] = None,
                          body: Optional[str] = None, tags: Optional[List[str]] = None,
                          pinned: bool = False) -> dict:
        """Create a workspace-owned annotation on a section.

        Args:
            section_id: Section the annotation is pinned to.
            title: Optional annotation title.
            body: Non-empty annotation body.
            tags: Annotation tags.
            pinned: Whether the annotation is pinned.

        Returns:
            Dictionary with the created annotation.
        """
        if section_id is None or section_id not in self.config.sections:
            return {"error": "section_not_found", "message": "The requested section was not found."}
        if body is None or not body.strip():
            return {"error": "validation_error", "message": "Annotation body must be non-empty."}
        ts = self.config.current_time
        aid = f"ann_{self.config.ann_counter:03d}"
        self.config.ann_counter += 1
        ann = Annotation(
            id=aid,
            section_id=section_id,
            author="workspace",
            title=title,
            body=body,
            tags=tags if tags is not None else [],
            pinned=pinned,
            created_at=ts,
            updated_at=ts,
        )
        self.config.annotations[aid] = ann
        self._advance_time()
        return {"annotation": self._annotation_dict(ann)}

    @tool
    def list_annotations(self, section_id: Optional[str] = None, document_id: Optional[str] = None,
                         author: Optional[str] = None) -> dict:
        """List annotations by section, document, or author.

        Args:
            section_id: Optional section filter.
            document_id: Optional document filter.
            author: Optional author filter.

        Returns:
            Dictionary with matching annotation rows.
        """
        if document_id is not None and document_id not in self.config.documents:
            return {"error": "document_not_found", "message": "The requested document was not found."}
        if section_id is not None and section_id not in self.config.sections:
            return {"error": "section_not_found", "message": "The requested section was not found."}
        rows = []
        for aid in sorted(self.config.annotations):
            a = self.config.annotations[aid]
            if section_id is not None and a.section_id != section_id:
                continue
            if document_id is not None:
                sec = self.config.sections.get(a.section_id)
                if sec is None or sec.document_id != document_id:
                    continue
            if author is not None and a.author != author:
                continue
            rows.append(self._annotation_dict(a))
        return {"annotations": rows}

    @tool
    def update_annotation(self, annotation_id: Optional[str] = None, title: Optional[str] = None,
                          body: Optional[str] = None, tags: Optional[List[str]] = None,
                          pinned: Optional[bool] = None) -> dict:
        """Update mutable annotation fields.

        Args:
            annotation_id: Annotation to update.
            title: New title.
            body: New non-empty body.
            tags: New tags.
            pinned: New pinned value.

        Returns:
            Dictionary with the updated annotation.
        """
        if annotation_id is None or annotation_id not in self.config.annotations:
            return {"error": "annotation_not_found", "message": "The annotation was not found."}
        ann = self.config.annotations[annotation_id]
        if ann.author != "workspace":
            return {"error": "permission_denied", "message": "Only the workspace can update this annotation."}
        if body is not None and not body.strip():
            return {"error": "validation_error", "message": "Annotation body must be non-empty."}
        if title is not None:
            ann.title = title
        if body is not None:
            ann.body = body
        if tags is not None:
            ann.tags = tags
        if pinned is not None:
            ann.pinned = pinned
        ann.updated_at = self.config.current_time
        self._advance_time()
        return {"annotation": self._annotation_dict(ann)}

    @tool
    def delete_annotation(self, annotation_id: Optional[str] = None) -> dict:
        """Delete a workspace-owned annotation.

        Args:
            annotation_id: Annotation to delete.

        Returns:
            Dictionary with deleted flag.
        """
        if annotation_id is None or annotation_id not in self.config.annotations:
            return {"error": "annotation_not_found", "message": "The annotation was not found."}
        ann = self.config.annotations[annotation_id]
        if ann.author != "workspace":
            return {"error": "permission_denied", "message": "Only the workspace can delete this annotation."}
        del self.config.annotations[annotation_id]
        return {"deleted": True}

    @tool
    def generate_compliance_report(self, device_type_ids: Optional[List[str]] = None,
                                   layer: Optional[str] = None) -> dict:
        """Generate the compliance gap report over current compliance maps.

        Args:
            device_type_ids: Device types to include; empty means all device types.
            layer: Optional layer restriction.

        Returns:
            Dictionary with per-device summaries, mappings, and gap rows.
        """
        if layer is not None and layer not in VALID_LAYERS:
            return {"error": "invalid_layer", "message": "layer must be null, detection, off_premises_signaling, or supervising_station."}
        ids = device_type_ids or []
        for did in ids:
            if did not in self.config.device_types:
                return {"error": "device_not_found", "message": f"The requested device_type_id {did} does not exist."}
        devices = [self.config.device_types[did] for did in sorted(self.config.device_types) if (not ids or did in ids)]
        report_devices = []
        for dev in devices:
            all_maps = [m for m in self.config.compliance_maps.values() if m.device_type_id == dev.id]
            if layer is not None:
                maps = [m for m in all_maps if m.layer == layer]
            else:
                maps = all_maps
            summary = self._device_summary(dev, maps, include_seed_layers=(layer is None))
            mappings = [
                {
                    "section_number": self.config.sections[m.section_id].section_number,
                    "layer": m.layer,
                    "status": m.status,
                }
                for m in sorted(maps, key=lambda m: (self._natural_key(self.config.sections[m.section_id].section_number), m.id))
            ]
            gaps = self._device_gaps(dev, all_maps, maps)
            report_devices.append({
                "device_type_id": dev.id,
                "name": dev.name,
                "summary": summary,
                "mappings": mappings,
                "gaps": gaps,
            })
        return {
            "workspace": "workspace",
            "generated_at": self.config.current_time,
            "layers": LAYER_ORDER if layer is None else [layer],
            "devices": report_devices,
        }


TOOL_CLASS = FireCodeReference
