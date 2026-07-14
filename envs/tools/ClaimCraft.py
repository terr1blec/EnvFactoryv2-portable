"""ClaimCraft — a Patent Prosecution simulation environment.

The agent plays a patent applicant navigating USPTO examination to obtain a granted
patent by discovering hidden patentability standards through repeated cycles of filing
claims, reading office actions, searching prior art, and crafting responses.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# Helper models (internal use only, not exposed to agent as parameter types)
# =============================================================================

class ClaimElement(BaseModel):
    """A building-block element for constructing claims."""
    element_id: str = Field(..., description="Identifier for this element, e.g. E1")
    description: str = Field(..., description="Human-readable description of this element")
    is_essential: bool = Field(default=False, description="Whether this element is essential to the inventive concept")


class RejectionInfo(BaseModel):
    """A single rejection within an Office Action."""
    claim_id: str = Field(..., description="ID of the rejected claim")
    statute: str = Field(..., pattern=r"^(102|103|112)$", description="Statutory basis: 102, 103, or 112")
    reasoning: str = Field(..., description="Examiner's reasoning text")
    cited_references: List[str] = Field(default=[], description="List of prior-art ref_ids cited")


class PendingAmendment(BaseModel):
    """An amendment submitted via amend_claims, held until next OA generation."""
    claim_id: str = Field(..., description="Claim ID being amended, or 'new' for a new claim")
    action: str = Field(..., pattern=r"^(cancel|replace|add)$", description="cancel / replace / add")
    elements: List[str] = Field(default=[], description="Element IDs for replace or add")
    is_independent: bool = Field(default=True, description="Whether the claim is independent")
    depends_on: Optional[str] = Field(default=None, description="Parent claim_id for dependent claims")


class PendingArgument(BaseModel):
    """A legal argument submitted via submit_argument, held until next OA generation."""
    argument_text: str = Field(..., description="Full text of the argument")
    target_claim_ids: Optional[List[str]] = Field(default=None, description="Which claims this targets; null = all rejected")


class BriefClaimInfo(BaseModel):
    """Claim summary info returned to the agent."""
    claim_id: str = Field(..., description="Claim identifier")
    text: str = Field(..., description="Assembled claim text")
    is_independent: bool = Field(..., description="Whether this is an independent claim")


# =============================================================================
# Entity models
# =============================================================================

class PatentApplication(BaseModel):
    """A patent application under examination."""
    app_id: str = Field(..., description="Unique identifier, e.g. APP-001")
    invention_id: str = Field(..., description="Which invention this application covers")
    title: str = Field(..., description="Invention title")
    status: str = Field(default="filed", pattern=r"^(filed|under_exam|oa_issued|final_rejected|allowed|abandoned)$")
    filing_day: int = Field(default=0, ge=0, description="Current day of prosecution")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls used")
    call_limit: int = Field(default=200, ge=1, description="Maximum tool calls before automatic loss")
    examiner_id: Optional[str] = Field(default=None, description="ID of assigned examiner")
    oa_count: int = Field(default=0, ge=0, description="Number of office actions received")
    is_active: bool = Field(default=True, description="False when patent is allowed or abandoned")
    interview_scheduled: bool = Field(default=False, description="True if an interview is scheduled but not yet held")


class Claim(BaseModel):
    """A single patent claim."""
    claim_id: str = Field(..., description="Unique identifier, e.g. cl-1")
    app_id: str = Field(..., description="Foreign key to the application")
    text: str = Field(..., description="Assembled claim text")
    status: str = Field(default="pending", pattern=r"^(pending|rejected_102|rejected_103|rejected_112|allowed|canceled)$")
    is_independent: bool = Field(default=True, description="True if independent claim")
    parent_claim_id: Optional[str] = Field(default=None, description="For dependent claims, the claim they depend from")
    rejection_reasoning: Optional[str] = Field(default=None, description="Examiner's reasoning for any rejection")
    elements: List[str] = Field(default=[], description="Element IDs used in this claim")


class OfficeAction(BaseModel):
    """An office action issued by the examiner."""
    oa_id: str = Field(..., description="Unique identifier, e.g. OA-001")
    app_id: str = Field(..., description="Foreign key to the application")
    action_type: str = Field(..., pattern=r"^(non_final|final|advisory|notice_of_allowance)$")
    issue_day: int = Field(..., ge=0, description="Prosecution day when issued")
    rejections: List[RejectionInfo] = Field(default=[], description="List of rejection objects")
    examiner_notes: Optional[str] = Field(default=None, description="Any hints or suggestions from the examiner")
    is_response_to: Optional[str] = Field(default=None, description="OA ID this is responding to")


class Invention(BaseModel):
    """An invention from the pool; static reference data."""
    invention_id: str = Field(..., description="Unique ID")
    title: str = Field(..., description="Title of the invention")
    specification: str = Field(..., description="Full written description")
    claim_elements: List[ClaimElement] = Field(..., description="Building blocks for assembling claims")
    inventive_concept: str = Field(default="", exclude=True, description="Hidden combination that makes the invention patentable")
    prior_art_overlaps: Dict[str, List[str]] = Field(default={}, exclude=True, description="Hidden: element_id -> list of ref_ids that partially disclose it")


class PriorArtReference(BaseModel):
    """A prior-art patent or publication."""
    ref_id: str = Field(..., description="Unique identifier, e.g. US-1001")
    title: str = Field(..., description="Title of the patent/publication")
    type: str = Field(..., pattern=r"^(patent|publication)$")
    abstract: str = Field(..., description="Brief description")
    disclosed_elements: Dict[str, List[str]] = Field(default_factory=dict, exclude=True, description="Hidden: invention_id -> list of element_ids disclosed")
    full_text: str = Field(..., description="Full text returned by read_prior_art")
    inventor: Optional[str] = Field(default=None, description="Inventor name if patent")
    filing_year: int = Field(..., ge=1970, description="Year of filing or publication")


class Examiner(BaseModel):
    """An examiner (hidden entity, never directly exposed)."""
    examiner_id: str = Field(..., description="Unique ID")
    name: str = Field(..., description="Display name")
    strictness: float = Field(default=0.5, ge=0.0, le=1.0, exclude=True, description="Hidden: how likely to maintain rejections")
    argument_sensitivity: float = Field(default=0.5, ge=0.0, le=1.0, exclude=True, description="Hidden: how responsive to arguments")
    allowance_rate_bucket: str = Field(default="medium", pattern=r"^(low|medium|high)$", exclude=True, description="Hidden: allowance tendency bucket")


class TeachingAwayPair(BaseModel):
    """A pair of references that teach away from combination."""
    ref_a: str = Field(..., description="First reference ID")
    ref_b: str = Field(..., description="Second reference ID")
    explanation: str = Field(..., description="Hidden explanation of why they teach away")


# =============================================================================
# Main State Model
# =============================================================================

def _default_inventions() -> Dict[str, Invention]:
    """Factory for the six-invention pool."""
    return {
        "INV-001": Invention(
            invention_id="INV-001",
            title="Self-Stabilizing Drone Landing Gear",
            specification=(
                "The present invention relates to landing gear for unmanned aerial vehicles (UAVs) or drones. "
                "Conventional drone landing gear is rigid and does not adapt to uneven terrain, leading to unstable "
                "landings and potential tip-overs. The invention provides a self-stabilizing landing gear system that "
                "dynamically adjusts leg extension based on real-time terrain sensing.\n\n"
                "The system includes a landing skid assembly attached to the drone fuselage, a gyroscopic stabilization "
                "mechanism that detects the drone's orientation during descent, a terrain-sensing LIDAR array that maps "
                "the landing surface, adaptive leg extension actuators that independently adjust each leg's length, and "
                "a microcontroller executing a terrain-matching algorithm that coordinates the LIDAR data with gyroscopic "
                "input to compute optimal leg positions.\n\n"
                "In a preferred embodiment, the microcontroller is an ARM Cortex-M7 running real-time sensor fusion "
                "software. The LIDAR array operates at 905 nm and generates a 3D point cloud of the landing zone. "
                "The gyroscopic mechanism provides 6-DOF orientation data. The adaptive leg actuators are linear "
                "servo motors with position feedback."
            ),
            claim_elements=[
                ClaimElement(element_id="E1", description="a landing skid assembly", is_essential=False),
                ClaimElement(element_id="E2", description="a gyroscopic stabilization mechanism", is_essential=False),
                ClaimElement(element_id="E3", description="a terrain-sensing LIDAR array", is_essential=False),
                ClaimElement(element_id="E4", description="an adaptive leg extension actuator", is_essential=False),
                ClaimElement(element_id="E5", description="a microcontroller executing a terrain-matching algorithm", is_essential=True),
            ],
            inventive_concept="Combination of LIDAR + gyroscopic stabilization + adaptive actuation as a closed-loop system",
            prior_art_overlaps={
                "E1": ["US-1004"],
                "E2": ["US-1005"],
                "E3": ["US-1006"],
                "E4": ["US-1004"],
                "E5": ["US-1006"],
            },
        ),
        "INV-002": Invention(
            invention_id="INV-002",
            title="Smart Irrigation Controller",
            specification=(
                "The present invention relates to an intelligent irrigation controller that optimizes water usage "
                "by combining real-time environmental data with evapotranspiration calculations. Conventional irrigation "
                "timers operate on fixed schedules and waste water by irrigating regardless of actual conditions.\n\n"
                "The invention includes a programmable watering schedule module that stores user-defined irrigation "
                "programs, a weather data receiver that obtains current and forecast weather information from local "
                "or remote sources, a soil moisture sensor interface that connects to one or more in-ground moisture "
                "sensors, an evapotranspiration (ET) calculator that computes crop water requirements based on weather "
                "data and soil conditions, and a valve actuator controller that operates irrigation valves.\n\n"
                "The ET calculator uses the Penman-Monteith equation modified with real-time soil moisture readings. "
                "The controller dynamically adjusts watering duration and frequency based on the combination of "
                "forecast precipitation, current soil moisture, and calculated ET rates."
            ),
            claim_elements=[
                ClaimElement(element_id="E1", description="a programmable watering schedule module", is_essential=False),
                ClaimElement(element_id="E2", description="a weather data receiver", is_essential=False),
                ClaimElement(element_id="E3", description="a soil moisture sensor interface", is_essential=False),
                ClaimElement(element_id="E4", description="an evapotranspiration calculator", is_essential=True),
                ClaimElement(element_id="E5", description="a valve actuator controller", is_essential=False),
            ],
            inventive_concept="Combining real-time soil moisture AND weather data to dynamically compute ET-based schedules",
            prior_art_overlaps={
                "E1": ["US-1001"],
                "E2": ["US-1002"],
                "E3": ["US-1003"],
                "E4": ["US-1002"],
                "E5": ["US-1001"],
            },
        ),
        "INV-003": Invention(
            invention_id="INV-003",
            title="Wearable Fall Detection Device",
            specification=(
                "The present invention relates to a wearable device for detecting falls in elderly or at-risk individuals. "
                "Existing fall detectors use simple accelerometer thresholding, which generates frequent false alarms "
                "from activities of daily living (ADL) such as sitting down quickly or jumping.\n\n"
                "The invention includes a body-worn accelerometer, a gyroscope sensor, a machine learning classifier "
                "that fuses accelerometer and gyroscope data to distinguish falls from ADL, a wireless emergency "
                "transceiver for sending alerts, and a barometric pressure altimeter that detects sudden altitude changes "
                "characteristic of falls.\n\n"
                "The machine learning classifier is a trained convolutional neural network that processes 2-second "
                "windows of sensor data. The barometric altimeter provides a secondary confirmation of falls by "
                "detecting rapid changes in elevation. When a fall is confirmed, the wireless transceiver sends "
                "an alert with the patient's GPS location to emergency contacts."
            ),
            claim_elements=[
                ClaimElement(element_id="E1", description="a body-worn accelerometer", is_essential=False),
                ClaimElement(element_id="E2", description="a gyroscope sensor", is_essential=False),
                ClaimElement(element_id="E3", description="a machine learning classifier", is_essential=True),
                ClaimElement(element_id="E4", description="a wireless emergency transceiver", is_essential=False),
                ClaimElement(element_id="E5", description="a barometric pressure altimeter", is_essential=False),
            ],
            inventive_concept="ML classifier fusing accelerometer + gyroscope + barometric data to distinguish falls from ADLs",
            prior_art_overlaps={
                "E1": ["US-1007"],
                "E2": ["US-1008"],
                "E3": ["US-1009"],
                "E4": ["US-1010"],
                "E5": [],
            },
        ),
        "INV-004": Invention(
            invention_id="INV-004",
            title="Biodegradable Food Packaging Composite",
            specification=(
                "The present invention relates to biodegradable food packaging materials. Conventional plastic packaging "
                "creates environmental pollution, while existing biodegradable alternatives lack the moisture barrier "
                "and antimicrobial properties needed for food preservation.\n\n"
                "The invention provides a multi-layer biodegradable composite material. It includes a cellulose fiber "
                "base layer providing structural integrity, a chitosan antimicrobial coating that inhibits bacterial "
                "growth, a beeswax moisture barrier that prevents water ingress, a PLA (polylactic acid) reinforcement "
                "mesh for mechanical strength, and a timed-release rosemary oil preservative that extends shelf life.\n\n"
                "The layers are applied sequentially: cellulose base, PLA mesh embedded in the cellulose, chitosan "
                "coating sprayed onto both surfaces, beeswax barrier on the outer surface, and rosemary oil encapsulated "
                "in the chitosan layer for timed release over 14 days."
            ),
            claim_elements=[
                ClaimElement(element_id="E1", description="a cellulose fiber base layer", is_essential=False),
                ClaimElement(element_id="E2", description="a chitosan antimicrobial coating", is_essential=False),
                ClaimElement(element_id="E3", description="a beeswax moisture barrier", is_essential=False),
                ClaimElement(element_id="E4", description="a PLA reinforcement mesh", is_essential=False),
                ClaimElement(element_id="E5", description="a timed-release rosemary oil preservative", is_essential=True),
            ],
            inventive_concept="Specific combination of chitosan + beeswax + PLA + rosemary oil for shelf-stable biodegradable packaging",
            prior_art_overlaps={
                "E1": ["US-1011"],
                "E2": ["US-1012"],
                "E3": ["US-1013"],
                "E4": ["US-1011"],
                "E5": ["US-1014"],
            },
        ),
        "INV-005": Invention(
            invention_id="INV-005",
            title="Remote Patient Medication Dispenser",
            specification=(
                "The present invention relates to a secure remote medication dispensing system for controlled substances. "
                "Existing pill dispensers lack the security and verification features needed for prescription opioids "
                "and other controlled medications in remote patient monitoring.\n\n"
                "The invention includes a secure medication cartridge receptacle that accepts pre-filled medication "
                "cartridges, a programmable dispensing timer that releases medication at prescribed intervals, a "
                "biometric patient identifier (fingerprint scanner) that verifies the patient's identity before "
                "dispensing, a cellular network transceiver that sends dispensing confirmations to a central monitoring "
                "server, and a tamper-evident seal sensor that detects any attempt to breach the cartridge.\n\n"
                "The system operates on battery backup and stores up to 30 days of dispensing logs locally. "
                "If the biometric identifier fails three times, the system locks and sends an alert."
            ),
            claim_elements=[
                ClaimElement(element_id="E1", description="a secure medication cartridge receptacle", is_essential=False),
                ClaimElement(element_id="E2", description="a programmable dispensing timer", is_essential=False),
                ClaimElement(element_id="E3", description="a biometric patient identifier", is_essential=True),
                ClaimElement(element_id="E4", description="a cellular network transceiver", is_essential=False),
                ClaimElement(element_id="E5", description="a tamper-evident seal sensor", is_essential=False),
            ],
            inventive_concept="Biometric ID + tamper detection + cellular confirmation for controlled-substance remote dispensing",
            prior_art_overlaps={
                "E1": ["US-1015"],
                "E2": ["US-1016"],
                "E3": ["US-1017"],
                "E4": ["US-1018"],
                "E5": ["US-1015"],
            },
        ),
        "INV-006": Invention(
            invention_id="INV-006",
            title="Solar Panel Self-Cleaning Coating",
            specification=(
                "The present invention relates to a self-cleaning coating for solar panels. Dust accumulation on solar "
                "panels reduces energy generation by 15-30% in arid regions. Existing cleaning methods require water "
                "and manual labor, which is costly and unsustainable.\n\n"
                "The invention provides a multi-layer coating applied to the glass surface of solar panels. It includes "
                "a hydrophobic SiO2 nanoparticle layer that repels water and dust, a photocatalytic TiO2 layer that "
                "breaks down organic contaminants when exposed to UV light, a UV-activated self-cleaning mechanism "
                "whereby the TiO2 layer creates reactive oxygen species that oxidize dirt, an anti-reflective surface "
                "texturing that improves light transmission, and a conductive static-dissipation layer that prevents "
                "electrostatic dust adhesion.\n\n"
                "The coating is applied by sol-gel deposition and is transparent to visible and near-IR wavelengths. "
                "The anti-reflective texturing is a moth-eye pattern with 200 nm periodicity."
            ),
            claim_elements=[
                ClaimElement(element_id="E1", description="a hydrophobic SiO2 nanoparticle layer", is_essential=False),
                ClaimElement(element_id="E2", description="a photocatalytic TiO2 layer", is_essential=False),
                ClaimElement(element_id="E3", description="a UV-activated self-cleaning mechanism", is_essential=False),
                ClaimElement(element_id="E4", description="an anti-reflective surface texturing", is_essential=True),
                ClaimElement(element_id="E5", description="a conductive static-dissipation layer", is_essential=False),
            ],
            inventive_concept="Combination of TiO2 photocatalysis + hydrophobic nanoparticles + anti-reflective texturing for passive self-cleaning",
            prior_art_overlaps={
                "E1": ["US-1019"],
                "E2": ["US-1020"],
                "E3": ["US-1020"],
                "E4": [],
                "E5": [],
            },
        ),
    }


def _default_prior_art() -> Dict[str, PriorArtReference]:
    """Factory for the 20 shared prior-art references."""
    return {
        "US-1001": PriorArtReference(
            ref_id="US-1001",
            title="Microcontroller-Based Irrigation Timer",
            type="patent",
            abstract="A programmable irrigation timer system using a microcontroller to execute watering schedules "
                      "based on user-set timing parameters. The system includes a valve actuator controller that "
                      "opens and closes solenoid valves according to the stored schedule.",
            disclosed_elements={
                "INV-002": ["E1", "E5"],
            },
            full_text=(
                "United States Patent US-1001\n"
                "Title: Microcontroller-Based Irrigation Timer\n"
                "Inventor: John Smith\n"
                "Filed: March 15, 2018\n\n"
                "ABSTRACT\n"
                "A programmable irrigation timer system using a microcontroller to execute watering schedules "
                "based on user-set timing parameters.\n\n"
                "BACKGROUND\n"
                "Conventional irrigation timers use electromechanical dials and are difficult to program. "
                "The present invention provides a digital microcontroller-based timer with an intuitive interface.\n\n"
                "DETAILED DESCRIPTION\n"
                "The system comprises a microcontroller (ATMega328P) connected to a real-time clock module, "
                "a keypad input interface, an LCD display, and solenoid valve drivers. The microcontroller "
                "stores a watering schedule in non-volatile memory and activates the valve drivers at programmed "
                "times. The valve actuator controller section (Fig. 2) uses MOSFET drivers to switch 24V AC "
                "solenoid valves. The system supports up to 8 independent watering zones with individual schedules. "
                "Each zone can be programmed for duration (1-99 minutes) and frequency (daily, every 2 days, weekly).\n\n"
                "The microcontroller runs a scheduling algorithm that checks the current time against stored "
                "programs and activates the appropriate zone valves. The user can enter program parameters "
                "through the keypad interface. While the system can receive input from a rain sensor (optional "
                "accessory), it does not incorporate weather forecast data or soil moisture feedback for "
                "dynamic schedule adjustment.\n\n"
                "CONCLUSION\n"
                "The invention provides a reliable, low-cost digital irrigation timer that replaces mechanical timers."
            ),
            inventor="John Smith",
            filing_year=2018,
        ),
        "US-1002": PriorArtReference(
            ref_id="US-1002",
            title="Weather-Adaptive Irrigation System",
            type="patent",
            abstract="An irrigation control system that receives weather data from remote sources and adjusts "
                      "watering schedules based on evapotranspiration calculations. The system uses the "
                      "Penman-Monteith equation to compute water requirements.",
            disclosed_elements={
                "INV-002": ["E2", "E4"],
            },
            full_text=(
                "United States Patent US-1002\n"
                "Title: Weather-Adaptive Irrigation System\n"
                "Inventor: Raj Patel\n"
                "Filed: June 22, 2020\n\n"
                "ABSTRACT\n"
                "An irrigation control system that receives weather data from remote sources and adjusts "
                "watering schedules based on evapotranspiration calculations.\n\n"
                "BACKGROUND\n"
                "Fixed-schedule irrigation wastes water by irrigating regardless of recent rainfall or "
                "evaporative demand. A system that adapts to weather conditions can significantly reduce "
                "water consumption.\n\n"
                "DETAILED DESCRIPTION\n"
                "The system includes a wireless communication module (WiFi/cellular) that receives weather "
                "data from online services including temperature, humidity, wind speed, solar radiation, "
                "and precipitation forecasts. An evapotranspiration calculator uses the Penman-Monteith "
                "equation to compute reference ET (ETo) from the weather data. The system then adjusts "
                "irrigation schedules based on the calculated water deficit.\n\n"
                "IMPORTANT NOTE: Soil moisture sensors are unreliable for irrigation scheduling due to "
                "spatial variability across agricultural fields. A single sensor reading cannot represent "
                "the moisture status of an entire zone. Therefore, this system relies exclusively on "
                "weather-based ET calculation rather than soil moisture feedback. Users are advised against "
                "combining this system with soil moisture sensors, as the conflicting data sources lead to "
                "suboptimal irrigation decisions.\n\n"
                "The system uses a PID control algorithm to match actual irrigation to ET-based targets. "
                "Valve actuation is controlled through standard 24V AC solenoid drivers.\n\n"
                "CONCLUSION\n"
                "The weather-adaptive system provides significant water savings compared to timer-only systems."
            ),
            inventor="Raj Patel",
            filing_year=2020,
        ),
        "US-1003": PriorArtReference(
            ref_id="US-1003",
            title="Soil Moisture Sensing Probe for Agriculture",
            type="patent",
            abstract="A soil moisture sensor probe that measures volumetric water content using time-domain "
                      "reflectometry. The probe outputs analog and digital signals for integration with "
                      "irrigation controllers.",
            disclosed_elements={
                "INV-002": ["E3"],
            },
            full_text=(
                "United States Patent US-1003\n"
                "Title: Soil Moisture Sensing Probe for Agriculture\n"
                "Inventor: Wei Zhang\n"
                "Filed: November 8, 2019\n\n"
                "ABSTRACT\n"
                "A soil moisture sensor probe using time-domain reflectometry for accurate measurement "
                "of volumetric water content in soil.\n\n"
                "DETAILED DESCRIPTION\n"
                "The probe consists of two parallel stainless steel rods (10 cm length, 3 mm diameter, "
                "spaced 2 cm apart) connected to a TDR circuit that measures the dielectric constant "
                "of the surrounding soil. The output is a 0-3V analog signal calibrated to 0-100% "
                "volumetric water content. The probe also includes a digital interface (I2C) for direct "
                "connection to microcontrollers.\n\n"
                "The probe is designed for permanent in-ground installation and includes a waterproof "
                "epoxy encapsulation. Measurement accuracy is ±2% VWC after soil-specific calibration. "
                "The probe consumes 15 mA during measurement and can be read every 5 minutes.\n\n"
                "The probe outputs both raw TDR readings and temperature-compensated moisture values. "
                "Multiple probes can be networked on a single I2C bus for zone-level monitoring.\n\n"
                "CONCLUSION\n"
                "A low-cost, accurate soil moisture sensor suitable for integration with automated irrigation systems."
            ),
            inventor="Wei Zhang",
            filing_year=2019,
        ),
        "US-1004": PriorArtReference(
            ref_id="US-1004",
            title="Drone Landing Gear with Shock Absorption",
            type="patent",
            abstract="A landing gear system for unmanned aerial vehicles featuring spring-loaded shock absorbers "
                      "that compress on landing to absorb impact energy. The legs are fixed-length but include "
                      "a passive spring-damper mechanism.",
            disclosed_elements={
                "INV-001": ["E1", "E4"],
            },
            full_text=(
                "United States Patent US-1004\n"
                "Title: Drone Landing Gear with Shock Absorption\n"
                "Inventor: Robert Jones\n"
                "Filed: January 12, 2021\n\n"
                "ABSTRACT\n"
                "A landing gear system for UAVs with spring-loaded shock absorbers.\n\n"
                "DETAILED DESCRIPTION\n"
                "The landing gear comprises a skid assembly attached to the drone fuselage via four "
                "strut assemblies. Each strut contains a coil spring and a hydraulic damper. The "
                "legs are of fixed length and cannot be actively extended or retracted. The spring "
                "preload is set at the factory and is not adjustable in the field.\n\n"
                "The skid assembly includes rubber pads on the bottom surface for additional shock "
                "attenuation. The total stroke of each shock absorber is 25 mm. The system is designed "
                "for landing on flat, prepared surfaces. No terrain adaptation mechanism is provided.\n\n"
                "CONCLUSION\n"
                "A passive shock-absorbing landing gear for UAVs operating from prepared landing sites."
            ),
            inventor="Robert Jones",
            filing_year=2021,
        ),
        "US-1005": PriorArtReference(
            ref_id="US-1005",
            title="Gyroscopic Stabilization for Aerial Vehicles",
            type="patent",
            abstract="A gyroscopic stabilization system for aerial vehicles that uses MEMS gyroscopes "
                      "to measure angular velocity and provides stabilization feedback to the flight controller.",
            disclosed_elements={
                "INV-001": ["E2"],
            },
            full_text=(
                "United States Patent US-1005\n"
                "Title: Gyroscopic Stabilization for Aerial Vehicles\n"
                "Inventor: Min-ju Kim\n"
                "Filed: August 5, 2020\n\n"
                "ABSTRACT\n"
                "A MEMS gyroscope-based stabilization system for aerial vehicles.\n\n"
                "DETAILED DESCRIPTION\n"
                "The system uses three-axis MEMS gyroscopes (IMU MPU-6050) to measure angular velocity "
                "of the airframe. The gyroscope data is fed to a Kalman filter that estimates "
                "orientation. The filter output is used by the flight controller for stabilization.\n\n"
                "The system operates at 1 kHz update rate and provides pitch, roll, and yaw rate "
                "measurements with ±250°/s range. The gyroscope data is used exclusively for in-flight "
                "stabilization and is not processed for landing gear control or terrain assessment.\n\n"
                "CONCLUSION\n"
                "A MEMS gyroscope stabilization module for improved flight stability."
            ),
            inventor="Min-ju Kim",
            filing_year=2020,
        ),
        "US-1006": PriorArtReference(
            ref_id="US-1006",
            title="LIDAR Terrain Mapping for UAV Navigation",
            type="patent",
            abstract="A LIDAR-based terrain mapping system for UAV navigation that generates 3D point clouds "
                      "of terrain for obstacle avoidance and path planning. Includes a microcontroller "
                      "that processes LIDAR data for navigation decisions.",
            disclosed_elements={
                "INV-001": ["E3", "E5"],
            },
            full_text=(
                "United States Patent US-1006\n"
                "Title: LIDAR Terrain Mapping for UAV Navigation\n"
                "Inventor: Yu Chen\n"
                "Filed: March 30, 2019\n\n"
                "ABSTRACT\n"
                "A LIDAR-based terrain mapping system for UAV navigation and obstacle avoidance.\n\n"
                "DETAILED DESCRIPTION\n"
                "The system comprises a 905 nm LIDAR sensor mounted on the UAV that generates a 3D "
                "point cloud of the surrounding terrain. The point cloud data is processed by a "
                "microcontroller (ARM Cortex-M4) that runs a terrain-matching algorithm to identify "
                "obstacles and safe landing zones. The microcontroller correlates the LIDAR data with "
                "GPS coordinates to build a terrain elevation map.\n\n"
                "The terrain-matching algorithm uses iterative closest point (ICP) registration to "
                "compare the sensed terrain with onboard digital elevation models. The system is designed "
                "for navigation purposes - identifying obstacles during flight and selecting safe "
                "flight paths. It is not used for active landing gear control or leg extension adjustment.\n\n"
                "The system can detect terrain features with 5 cm vertical resolution at altitudes up "
                "to 50 meters. The point cloud is updated at 10 Hz.\n\n"
                "CONCLUSION\n"
                "A LIDAR-based system for UAV terrain mapping and obstacle avoidance during navigation."
            ),
            inventor="Yu Chen",
            filing_year=2019,
        ),
        "US-1007": PriorArtReference(
            ref_id="US-1007",
            title="Wearable Accelerometer-Based Activity Monitor",
            type="patent",
            abstract="A wearable device that uses a single accelerometer to monitor physical activity. The device "
                      "classifies activities as walking, running, or stationary using threshold-based algorithms.",
            disclosed_elements={
                "INV-003": ["E1"],
            },
            full_text=(
                "United States Patent US-1007\n"
                "Title: Wearable Accelerometer-Based Activity Monitor\n"
                "Inventor: Sarah Brown\n"
                "Filed: February 10, 2018\n\n"
                "ABSTRACT\n"
                "A wearable activity monitor using a single accelerometer for activity classification.\n\n"
                "DETAILED DESCRIPTION\n"
                "The device contains a MEMS accelerometer (ADXL345) worn on the wrist. Signal processing "
                "algorithms compute step count, activity intensity, and sleep duration using threshold-based "
                "classification. The device achieves 90% accuracy for walking vs. running discrimination "
                "but has limited accuracy for fall detection, producing frequent false positives from "
                "rapid arm movements.\n\n"
                "CONCLUSION\n"
                "An accelerometer-based wearable for general activity monitoring."
            ),
            inventor="Sarah Brown",
            filing_year=2018,
        ),
        "US-1008": PriorArtReference(
            ref_id="US-1008",
            title="Gyroscope-Based Gesture Recognition System",
            type="patent",
            abstract="A gesture recognition system using MEMS gyroscopes to detect hand and body movements. "
                      "The system classifies gestures such as swipes, circles, and shakes.",
            disclosed_elements={
                "INV-003": ["E2"],
            },
            full_text=(
                "United States Patent US-1008\n"
                "Title: Gyroscope-Based Gesture Recognition System\n"
                "Inventor: Hyun-woo Lee\n"
                "Filed: May 15, 2020\n\n"
                "ABSTRACT\n"
                "A gesture recognition system using MEMS gyroscopes to detect hand and body movements.\n\n"
                "DETAILED DESCRIPTION\n"
                "The system uses a three-axis gyroscope to measure angular velocity and classify gestures. "
                "The gyroscope data is processed by a machine learning classifier (support vector machine) "
                "that identifies gesture patterns. The system achieves 94% accuracy for six predefined gestures.\n\n"
                "IMPORTANT NOTE: Gyroscopes are unsuitable for fall detection due to drift over time. "
                "The angular velocity integration required for orientation estimation accumulates error "
                "rapidly, making gyroscope-only fall detection unreliable. Gyroscopes should be used "
                "for short-duration gesture recognition only, not for safety-critical fall monitoring.\n\n"
                "CONCLUSION\n"
                "A gyroscope-based system for accurate gesture recognition in consumer electronics."
            ),
            inventor="Hyun-woo Lee",
            filing_year=2020,
        ),
        "US-1009": PriorArtReference(
            ref_id="US-1009",
            title="Neural Network Fall Classifier for Elderly Monitoring",
            type="publication",
            abstract="A publication describing a convolutional neural network trained on accelerometer data "
                      "to detect falls in elderly patients. The network achieves 96% sensitivity and 92% "
                      "specificity using single-sensor input.",
            disclosed_elements={
                "INV-003": ["E3"],
            },
            full_text=(
                "Academic Publication\n"
                "Title: Neural Network Fall Classifier for Elderly Monitoring\n"
                "Author: Li Wang\n"
                "Published: 2021\n\n"
                "ABSTRACT\n"
                "We present a convolutional neural network for fall detection using single accelerometer input. "
                "The network processes 2-second windows of acceleration data and classifies falls vs. ADL. "
                "Network architecture: 3 convolutional layers followed by 2 dense layers.\n\n"
                "DETAILED DESCRIPTION\n"
                "Training data: 5000 simulated falls and 15000 ADL samples from 20 subjects. The model "
                "achieves 96% sensitivity and 92% specificity on held-out test data. However, false "
                "positives remain elevated for activities involving rapid sitting, jumping, and stair "
                "descent. The authors note that additional sensor modalities (gyroscope, barometer) "
                "could potentially improve discrimination accuracy.\n\n"
                "CONCLUSION\n"
                "A CNN-based approach to fall detection with good but imperfect accuracy using accelerometer data alone."
            ),
            inventor="Li Wang",
            filing_year=2021,
        ),
        "US-1010": PriorArtReference(
            ref_id="US-1010",
            title="Wireless Emergency Alert Wearable",
            type="patent",
            abstract="A wearable emergency alert device with cellular connectivity. The device includes a "
                      "push-button for manual alert activation and GPS location reporting.",
            disclosed_elements={
                "INV-003": ["E4"],
            },
            full_text=(
                "United States Patent US-1010\n"
                "Title: Wireless Emergency Alert Wearable\n"
                "Inventor: Emily Davis\n"
                "Filed: July 22, 2019\n\n"
                "ABSTRACT\n"
                "A wearable emergency alert device with cellular connectivity and GPS.\n\n"
                "DETAILED DESCRIPTION\n"
                "The device is worn as a pendant or wristband and contains a cellular transceiver (4G LTE), "
                "GPS receiver, push button, and battery. When the user presses the button, the device "
                "sends an alert with GPS coordinates to a monitoring service. The device does not include "
                "any automatic fall detection sensors or algorithms.\n\n"
                "CONCLUSION\n"
                "A manual-trigger emergency alert wearable with cellular communication."
            ),
            inventor="Emily Davis",
            filing_year=2019,
        ),
        "US-1011": PriorArtReference(
            ref_id="US-1011",
            title="Cellulose-Based Biodegradable Packaging Material",
            type="patent",
            abstract="A biodegradable packaging material made from cellulose fibers reinforced with PLA mesh. "
                      "The material is compostable and suitable for dry goods packaging.",
            disclosed_elements={
                "INV-004": ["E1", "E4"],
            },
            full_text=(
                "United States Patent US-1011\n"
                "Title: Cellulose-Based Biodegradable Packaging Material\n"
                "Inventor: Carlos Garcia\n"
                "Filed: April 10, 2020\n\n"
                "ABSTRACT\n"
                "A biodegradable packaging material using cellulose fiber with PLA reinforcement.\n\n"
                "DETAILED DESCRIPTION\n"
                "The material comprises a cellulose fiber mat (80% by weight) embedded with a PLA "
                "mesh (20% by weight) for mechanical reinforcement. The material is formed by wet-laying "
                "cellulose fibers and pressing a PLA mesh into the sheet during drying. The resulting "
                "composite has tensile strength of 45 MPa and degrades in 90 days in commercial composting.\n\n"
                "The material does not include any antimicrobial coating, moisture barrier, or "
                "preservative release mechanism. It is designed for dry goods such as cereal or pasta.\n\n"
                "CONCLUSION\n"
                "A cellulose-PLA composite for biodegradable dry-goods packaging."
            ),
            inventor="Carlos Garcia",
            filing_year=2020,
        ),
        "US-1012": PriorArtReference(
            ref_id="US-1012",
            title="Chitosan Food Preservative Coating",
            type="patent",
            abstract="An edible chitosan-based coating for fresh produce that inhibits microbial growth. "
                      "The coating is applied as a spray and forms a transparent antimicrobial film.",
            disclosed_elements={
                "INV-004": ["E2"],
            },
            full_text=(
                "United States Patent US-1012\n"
                "Title: Chitosan Food Preservative Coating\n"
                "Inventor: Yuki Tanaka\n"
                "Filed: September 5, 2018\n\n"
                "ABSTRACT\n"
                "An edible chitosan coating that extends shelf life of fresh produce by inhibiting microbial growth.\n\n"
                "DETAILED DESCRIPTION\n"
                "The coating is formed from chitosan (derived from crab shells) dissolved in acetic acid "
                "solution (2% w/v). The solution is sprayed onto produce and dries to form a transparent "
                "film. The chitosan film provides antimicrobial activity against E. coli, S. aureus, "
                "and fungi. The coating alone does not provide a moisture barrier or timed-release functionality.\n\n"
                "CONCLUSION\n"
                "A chitosan-based antimicrobial coating for fresh produce preservation."
            ),
            inventor="Yuki Tanaka",
            filing_year=2018,
        ),
        "US-1013": PriorArtReference(
            ref_id="US-1013",
            title="Beeswax Emulsion for Moisture Barrier Films",
            type="patent",
            abstract="A beeswax emulsion that can be applied to paper or cellulose substrates to create "
                      "a water-resistant moisture barrier. The emulsion is food-safe and biodegradable.",
            disclosed_elements={
                "INV-004": ["E3"],
            },
            full_text=(
                "United States Patent US-1013\n"
                "Title: Beeswax Emulsion for Moisture Barrier Films\n"
                "Inventor: Hans Mueller\n"
                "Filed: February 18, 2019\n\n"
                "ABSTRACT\n"
                "A beeswax emulsion for creating moisture barrier coatings on paper packaging.\n\n"
                "DETAILED DESCRIPTION\n"
                "The emulsion comprises beeswax (30% w/w), water (65%), and lecithin emulsifier (5%). "
                "It is applied by spray or brush and dries to form a continuous hydrophobic layer. "
                "Water vapor transmission rate is reduced by 85% compared to uncoated paper.\n\n"
                "The coating does not include any antimicrobial agents or preservative release systems. "
                "It is designed as a standalone moisture barrier.\n\n"
                "CONCLUSION\n"
                "A beeswax-based moisture barrier coating for paper packaging."
            ),
            inventor="Hans Mueller",
            filing_year=2019,
        ),
        "US-1014": PriorArtReference(
            ref_id="US-1014",
            title="Rosemary Oil as Natural Food Preservative",
            type="publication",
            abstract="A study demonstrating the antimicrobial and antioxidant properties of rosemary essential oil "
                      "for food preservation. The oil inhibits lipid oxidation and bacterial growth.",
            disclosed_elements={
                "INV-004": ["E5"],
            },
            full_text=(
                "Academic Publication\n"
                "Title: Rosemary Oil as Natural Food Preservative\n"
                "Author: Chidi Okafor\n"
                "Published: 2020\n\n"
                "ABSTRACT\n"
                "We demonstrate that rosemary essential oil has potent antimicrobial and antioxidant "
                "activity suitable for food preservation applications.\n\n"
                "DETAILED DESCRIPTION\n"
                "Rosemary oil was tested at concentrations of 0.5-5% v/v against common food pathogens. "
                "At 2% concentration, it inhibited L. monocytogenes, S. aureus, and E. coli growth "
                "by >99% over 48 hours. The oil was applied directly to food surfaces. No encapsulation "
                "or timed-release mechanism was used - the oil was applied as a free liquid.\n\n"
                "The study notes that the volatile compounds in rosemary oil (1,8-cineole, camphor, "
                "alpha-pinene) degrade rapidly when exposed to air, limiting its effective preservation "
                "period to approximately 3-4 days without encapsulation.\n\n"
                "CONCLUSION\n"
                "Rosemary oil shows promise as a natural food preservative, though stability and "
                "release rate remain challenges for extended shelf life applications."
            ),
            inventor="Chidi Okafor",
            filing_year=2020,
        ),
        "US-1015": PriorArtReference(
            ref_id="US-1015",
            title="Secure Medication Cartridge System",
            type="patent",
            abstract="A secure medication cartridge system with tamper-evident seals and a locking receptacle. "
                      "The cartridges are pre-filled and verified before dispensing.",
            disclosed_elements={
                "INV-005": ["E1", "E5"],
            },
            full_text=(
                "United States Patent US-1015\n"
                "Title: Secure Medication Cartridge System\n"
                "Inventor: Raj Patel\n"
                "Filed: January 20, 2022\n\n"
                "ABSTRACT\n"
                "A secure medication cartridge system with tamper-evident seals and locking receptacle.\n\n"
                "DETAILED DESCRIPTION\n"
                "The system comprises pre-filled medication cartridges with tamper-evident seals "
                "(break-away tabs that show visible evidence of tampering). The receptacle includes "
                "a solenoid lock that secures the cartridge in place. The receptacle has electrical "
                "contacts that read an RFID tag on the cartridge for verification.\n\n"
                "The system does not include biometric identification, programmable dispensing timer, "
                "or cellular connectivity. It is a mechanical security system for cartridge storage.\n\n"
                "CONCLUSION\n"
                "A secure cartridge-and-receptacle system for medication storage with tamper detection."
            ),
            inventor="Raj Patel",
            filing_year=2022,
        ),
        "US-1016": PriorArtReference(
            ref_id="US-1016",
            title="Programmable Pill Dispenser with Timer",
            type="patent",
            abstract="A pill dispenser with a programmable timer that releases medication at set intervals. "
                      "Includes audible and visual alerts when medication is due.",
            disclosed_elements={
                "INV-005": ["E2"],
            },
            full_text=(
                "United States Patent US-1016\n"
                "Title: Programmable Pill Dispenser with Timer\n"
                "Inventor: Karen Thompson\n"
                "Filed: November 15, 2019\n\n"
                "ABSTRACT\n"
                "A programmable pill dispenser with timer-based medication release.\n\n"
                "DETAILED DESCRIPTION\n"
                "The dispenser has multiple compartments arranged on a rotating disk. A programmable "
                "microcontroller controls a stepper motor that rotates the disk to release pills at "
                "preset times. The device includes auditory and visual alerts when medication is due.\n\n"
                "The dispenser does not include biometric patient identification, cellular communication, "
                "or tamper-evident cartridge features. It is an open-tray system where the user "
                "accesses the pills directly from the rotated compartment.\n\n"
                "CONCLUSION\n"
                "A programmable timer-based pill dispenser for medication scheduling."
            ),
            inventor="Karen Thompson",
            filing_year=2019,
        ),
        "US-1017": PriorArtReference(
            ref_id="US-1017",
            title="Biometric Patient Identification System",
            type="patent",
            abstract="A biometric identification system using fingerprint scanning for patient verification "
                      "in healthcare settings. The system matches fingerprints against a database.",
            disclosed_elements={
                "INV-005": ["E3"],
            },
            full_text=(
                "United States Patent US-1017\n"
                "Title: Biometric Patient Identification System\n"
                "Inventor: Kenji Nakamura\n"
                "Filed: June 30, 2020\n\n"
                "ABSTRACT\n"
                "A biometric patient identification system using fingerprint scanners.\n\n"
                "DETAILED DESCRIPTION\n"
                "The system uses an optical fingerprint scanner (500 dpi) to capture fingerprint images. "
                "The images are processed by a microcontroller that extracts minutiae features and "
                "matches them against a pre-enrolled patient database. The system provides a match/no-match "
                "decision within 500 ms.\n\n"
                "The system is designed for hospital check-in kiosks and medication dispensing verification. "
                "It does not include medication dispensing hardware, timers, or cellular communication.\n\n"
                "CONCLUSION\n"
                "A fingerprint-based biometric patient identification system for healthcare settings."
            ),
            inventor="Kenji Nakamura",
            filing_year=2020,
        ),
        "US-1018": PriorArtReference(
            ref_id="US-1018",
            title="Cellular-Connected Remote Health Monitor",
            type="patent",
            abstract="A cellular-connected remote health monitoring device for transmitting patient "
                      "vital signs to healthcare providers. Includes GPS location tracking.",
            disclosed_elements={
                "INV-005": ["E4"],
            },
            full_text=(
                "United States Patent US-1018\n"
                "Title: Cellular-Connected Remote Health Monitor\n"
                "Inventor: Marco Rossi\n"
                "Filed: March 12, 2021\n\n"
                "ABSTRACT\n"
                "A cellular-connected device for remote patient health monitoring.\n\n"
                "DETAILED DESCRIPTION\n"
                "The device includes a 4G LTE cellular transceiver for data transmission, GPS for location, "
                "and Bluetooth for connecting to peripheral sensors (heart rate, blood pressure). "
                "Patient data is transmitted to a cloud-based monitoring platform every 15 minutes.\n\n"
                "The device is designed for vital signs monitoring, not for medication dispensing. "
                "It does not include any medication storage, dispensing mechanisms, or biometric "
                "identification for medication access control.\n\n"
                "CONCLUSION\n"
                "A cellular-connected remote monitoring device for patient vital signs."
            ),
            inventor="Marco Rossi",
            filing_year=2021,
        ),
        "US-1019": PriorArtReference(
            ref_id="US-1019",
            title="Hydrophobic Silica Nanoparticle Coating",
            type="patent",
            abstract="A hydrophobic coating formulation using SiO2 nanoparticles. The coating creates a "
                      "superhydrophobic surface with water contact angle >150 degrees.",
            disclosed_elements={
                "INV-006": ["E1"],
            },
            full_text=(
                "United States Patent US-1019\n"
                "Title: Hydrophobic Silica Nanoparticle Coating\n"
                "Inventor: Erik Andersson\n"
                "Filed: July 8, 2020\n\n"
                "ABSTRACT\n"
                "A superhydrophobic coating using SiO2 nanoparticles for self-cleaning surfaces.\n\n"
                "DETAILED DESCRIPTION\n"
                "The coating formulation consists of 20 nm SiO2 nanoparticles functionalized with "
                "fluorosilane, dispersed in isopropanol. The coating is applied by spray coating and "
                "cures at room temperature. The resulting surface has water contact angle >150 degrees "
                "and a sliding angle <5 degrees. The coating provides passive self-cleaning via the "
                "lotus effect - water droplets pick up dust and roll off.\n\n"
                "The coating does not include photocatalytic properties, UV activation, anti-reflective "
                "texturing, or static dissipation features.\n\n"
                "CONCLUSION\n"
                "A hydrophobic SiO2 nanoparticle coating for self-cleaning surfaces."
            ),
            inventor="Erik Andersson",
            filing_year=2020,
        ),
        "US-1020": PriorArtReference(
            ref_id="US-1020",
            title="TiO2 Photocatalytic Self-Cleaning Glass",
            type="patent",
            abstract="A self-cleaning glass coating using photocatalytic TiO2 that breaks down organic "
                      "dirt when exposed to UV light. The coating is transparent and durable.",
            disclosed_elements={
                "INV-006": ["E2", "E3"],
            },
            full_text=(
                "United States Patent US-1020\n"
                "Title: TiO2 Photocatalytic Self-Cleaning Glass\n"
                "Inventor: Wei Liu\n"
                "Filed: November 20, 2019\n\n"
                "ABSTRACT\n"
                "A self-cleaning glass coating using photocatalytic titanium dioxide.\n\n"
                "DETAILED DESCRIPTION\n"
                "A 50 nm layer of anatase TiO2 is deposited on glass by chemical vapor deposition. "
                "When exposed to UV light (wavelength <385 nm), the TiO2 generates reactive oxygen "
                "species that oxidize organic contaminants on the surface. This UV-activated self-cleaning "
                "mechanism breaks down dirt, oil, and microbial films.\n\n"
                "The coating provides only photocatalytic cleaning. It does not include hydrophobic "
                "nanoparticles, anti-reflective texturing, or static dissipation. The surface remains "
                "hydrophilic (water contact angle <10 degrees under UV), which aids in washing away "
                "degraded dirt.\n\n"
                "CONCLUSION\n"
                "A TiO2-based photocatalytic self-cleaning coating for architectural glass."
            ),
            inventor="Wei Liu",
            filing_year=2019,
        ),
    }


def _default_examiners() -> Dict[str, Examiner]:
    """Factory for the three examiners."""
    return {
        "EXAM-01": Examiner(
            examiner_id="EXAM-01",
            name="Dr. Patel",
            strictness=0.3,
            argument_sensitivity=0.8,
            allowance_rate_bucket="high",
        ),
        "EXAM-02": Examiner(
            examiner_id="EXAM-02",
            name="Dr. Kowalski",
            strictness=0.7,
            argument_sensitivity=0.2,
            allowance_rate_bucket="low",
        ),
        "EXAM-03": Examiner(
            examiner_id="EXAM-03",
            name="Dr. Chen",
            strictness=0.5,
            argument_sensitivity=0.5,
            allowance_rate_bucket="medium",
        ),
    }


def _default_teaching_away() -> List[TeachingAwayPair]:
    """Hidden teaching-away relationships between reference pairs."""
    return [
        TeachingAwayPair(
            ref_a="US-1002",
            ref_b="US-1003",
            explanation="US-1002 explicitly states that soil moisture sensors are unreliable for irrigation "
                       "scheduling due to spatial variability, teaching away from combining weather-based "
                       "ET calculation with soil moisture sensing.",
        ),
        TeachingAwayPair(
            ref_a="US-1008",
            ref_b="US-1007",
            explanation="US-1008 explicitly states that gyroscopes are unsuitable for fall detection due "
                       "to drift, teaching away from combining gyroscope-based gesture recognition with "
                       "accelerometer-based activity monitoring for fall detection.",
        ),
        TeachingAwayPair(
            ref_a="US-1008",
            ref_b="US-1009",
            explanation="US-1008 explicitly warns against using gyroscopes for fall detection, teaching "
                       "away from combining gyroscope data with neural network fall classifiers.",
        ),
    ]


def _default_unexpected_results() -> Dict[str, List[str]]:
    """Hidden element combinations that produce unexpected synergistic results (keyed by invention_id)."""
    return {
        "INV-004": ["E3", "E4", "E5"],  # chitosan + beeswax + rosemary oil = synergistic antimicrobial
    }


class ClaimCraftState(BaseModel):
    """Top-level state model holding the full ClaimCraft environment state."""

    # System counters (for deterministic ID generation)
    next_app_id: int = Field(default=1, ge=1, description="Counter for generating application IDs")
    next_claim_id: int = Field(default=1, ge=1, description="Counter for generating claim IDs")
    next_oa_id: int = Field(default=1, ge=1, description="Counter for generating OA IDs")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls across all applications")

    # Invention selection (set by config or defaults to INV-001)
    invention_id: str = Field(default="INV-001", description="ID of the invention being used this episode")

    # Static reference data
    inventions: Dict[str, Invention] = Field(default_factory=_default_inventions, description="Pool of inventions")
    prior_art: Dict[str, PriorArtReference] = Field(default_factory=_default_prior_art, description="Pool of prior-art references")
    examiners: Dict[str, Examiner] = Field(default_factory=_default_examiners, description="Pool of examiners")

    # Hidden reference data (excluded from model_dump)
    teaching_away_pairs: List[TeachingAwayPair] = Field(default_factory=_default_teaching_away, exclude=True, description="Hidden teaching-away pairs")
    unexpected_results: Dict[str, List[str]] = Field(default_factory=_default_unexpected_results, exclude=True, description="Hidden unexpected-results combinations")

    # Dynamic application state
    application: Optional[PatentApplication] = Field(default=None, description="Current patent application")
    claims: Dict[str, Claim] = Field(default={}, description="Claims for the current application")
    office_actions: Dict[str, OfficeAction] = Field(default={}, description="Office actions for the current application")
    last_oa_id: Optional[str] = Field(default=None, description="ID of the most recent Office Action")

    # Examiner tracking
    available_examiner_ids: List[str] = Field(default=["EXAM-01", "EXAM-02", "EXAM-03"], description="Examiner IDs not yet assigned")

    # Pending response state
    pending_amendments: List[PendingAmendment] = Field(default=[], description="Amendments pending examiner review")
    pending_arguments: List[PendingArgument] = Field(default=[], description="Arguments pending examiner review")

    # Timeline tracking
    pending_first_oa: bool = Field(default=False, description="Whether first OA generation is pending")
    first_oa_delay: int = Field(default=45, description="Days required before first OA is generated")
    response_pending: bool = Field(default=False, description="Whether a response is awaiting examiner review")
    next_oa_delay: int = Field(default=30, description="Days required before next OA is generated after response")
    response_submitted_day: int = Field(default=0, description="Day when the most recent response was submitted")
    interview_scheduled_day: Optional[int] = Field(default=None, description="Day on which the interview is scheduled")
    interview_topics: List[str] = Field(default=[], description="Topics for the scheduled interview")
    interview_boost_applied: bool = Field(default=False, description="Whether interview boost has been consumed")


DATABASE_SCHEMA = [
    ClaimElement, RejectionInfo, PendingAmendment, PendingArgument, BriefClaimInfo,
    PatentApplication, Claim, OfficeAction, Invention, PriorArtReference, Examiner,
    TeachingAwayPair, ClaimCraftState,
]


# =============================================================================
# Environment Class
# =============================================================================

class ClaimCraft:
    """Patent prosecution simulation environment.

    The agent plays a patent applicant trying to obtain a granted patent by discovering
    hidden patentability standards through repeated cycles of filing claims, reading
    office actions, searching prior art, and crafting responses.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ClaimCraftState(**config)

    # -------------------------------------------------------------------------
    # Internal helpers
    # -------------------------------------------------------------------------

    def _inc_calls(self) -> None:
        """Increment total call counter on every tool invocation."""
        self.config.total_calls += 1
        if self.config.application is not None:
            self.config.application.total_calls = self.config.total_calls

    def _check_call_limit(self) -> Optional[str]:
        """Check if the call limit has been reached. Returns error message or None."""
        if self.config.application is not None and self.config.application.total_calls >= self.config.application.call_limit:
            self.config.application.is_active = False
            self.config.application.status = "abandoned"
            return "Call limit of 200 reached. The application is abandoned due to excessive prosecution costs."
        return None

    def _next_app_id(self) -> str:
        """Generate the next application ID deterministically."""
        n = self.config.next_app_id
        self.config.next_app_id = n + 1
        return f"APP-{n:03d}"

    def _next_claim_id(self) -> str:
        """Generate the next claim ID deterministically."""
        n = self.config.next_claim_id
        self.config.next_claim_id = n + 1
        return f"cl-{n}"

    def _next_oa_id(self) -> str:
        """Generate the next office-action ID deterministically."""
        n = self.config.next_oa_id
        self.config.next_oa_id = n + 1
        return f"OA-{n:03d}"

    def _get_invention(self) -> Invention:
        """Get the invention for the current application. Assumes application exists."""
        return self.config.inventions[self.config.application.invention_id]

    def _get_examiner(self) -> Examiner:
        """Get the examiner for the current application. Assumes examiner assigned."""
        return self.config.examiners[self.config.application.examiner_id]

    def _get_last_oa(self) -> Optional[OfficeAction]:
        """Get the most recent office action."""
        if self.config.last_oa_id is None:
            return None
        return self.config.office_actions.get(self.config.last_oa_id)

    def _assembled_claim_text(self, element_ids: List[str], invention: Invention) -> str:
        """Assemble claim text from element descriptions."""
        descs = []
        for eid in element_ids:
            for ce in invention.claim_elements:
                if ce.element_id == eid:
                    descs.append(ce.description)
                    break
        if not descs:
            return ""
        if len(descs) == 1:
            return descs[0]
        return "A system comprising: " + "; ".join(descs[:-1]) + "; and " + descs[-1] + "."

    def _find_element_description(self, element_id: str, invention: Invention) -> Optional[str]:
        """Find the description text for a given element_id."""
        for ce in invention.claim_elements:
            if ce.element_id == element_id:
                return ce.description
        return None

    def _reference_discloses_element(self, ref_id: str, invention_id: str, element_id: str) -> bool:
        """Check if a prior-art reference discloses an element (strict match or BRI overlap)."""
        ref = self.config.prior_art.get(ref_id)
        if ref is None:
            return False

        # Strict match: directly in disclosed_elements
        disclosed = ref.disclosed_elements.get(invention_id, [])
        if element_id in disclosed:
            return True

        # BRI overlap: listed in invention's prior_art_overlaps
        invention = self.config.inventions.get(invention_id)
        if invention is not None:
            overlaps = invention.prior_art_overlaps.get(element_id, [])
            if ref_id in overlaps:
                return True

        return False

    def _find_references_for_claim(self, claim: Claim) -> List[str]:
        """Find all prior-art references that disclose at least one element of the claim (under BRI)."""
        invention_id = self.config.application.invention_id
        refs_found: set = set()
        for elem_id in claim.elements:
            for ref_id in self.config.prior_art:
                if self._reference_discloses_element(ref_id, invention_id, elem_id):
                    refs_found.add(ref_id)
        return sorted(refs_found)

    def _find_single_ref_covering_all(self, claim: Claim) -> Optional[str]:
        """Check if any single prior-art reference covers ALL claim elements (under BRI)."""
        invention_id = self.config.application.invention_id
        for ref_id in self.config.prior_art:
            covers_all = True
            for elem_id in claim.elements:
                if not self._reference_discloses_element(ref_id, invention_id, elem_id):
                    covers_all = False
                    break
            if covers_all:
                return ref_id
        return None

    def _find_minimal_combination(self, claim: Claim) -> Optional[List[str]]:
        """Find a minimal set of references that together cover all elements (for §103)."""
        invention_id = self.config.application.invention_id
        uncovered = set(claim.elements)
        chosen: List[str] = []

        while uncovered:
            best_ref = None
            best_covered: set = set()
            for ref_id in sorted(self.config.prior_art.keys()):
                covered = set()
                for elem_id in uncovered:
                    if self._reference_discloses_element(ref_id, invention_id, elem_id):
                        covered.add(elem_id)
                if len(covered) > len(best_covered):
                    best_covered = covered
                    best_ref = ref_id
            if best_ref is None or len(best_covered) == 0:
                return None
            chosen.append(best_ref)
            uncovered -= best_covered

        return chosen

    def _check_teaching_away(self, ref_ids: List[str]) -> Optional[str]:
        """Check if any pair of references in the list teach away from combination.
        Returns the explanation if a teaching-away relationship exists, else None."""
        ref_set = set(ref_ids)
        for pair in self.config.teaching_away_pairs:
            if pair.ref_a in ref_set and pair.ref_b in ref_set:
                return pair.explanation
        return None

    def _check_unexpected_results(self, claim: Claim) -> bool:
        """Check if the claim's elements match an unexpected-results combination."""
        elem_set = set(claim.elements)
        inv_id = self.config.application.invention_id
        ur_key = self.config.unexpected_results.get(inv_id)
        if ur_key is None:
            return False
        return set(ur_key).issubset(elem_set)

    def _examiner_arg_response(self, examiner: Examiner, single_ref: Optional[str],
                                combo_refs: Optional[List[str]], no_single_ref_argued: bool,
                                teaching_away_found: bool, unexpected_results_found: bool,
                                claim: Claim) -> Optional[str]:
        """Generate the examiner's written response to the applicant's arguments.

        Returns None if no arguments were made or the response text otherwise.
        """
        if not self.config.pending_arguments:
            return None

        lines = []
        examiner_name = examiner.name

        if no_single_ref_argued and single_ref is not None:
            if examiner.argument_sensitivity < 0.5:
                lines.append(
                    f"The argument that no single reference teaches all elements was considered "
                    f"but is not persuasive. Under the broadest reasonable interpretation, "
                    f"the cited reference {single_ref} discloses every limitation of the claim."
                )
            else:
                lines.append(
                    f"The argument that no single reference teaches all elements is well-taken "
                    f"and has been considered."
                )

        if teaching_away_found:
            lines.append(
                f"The teaching-away argument has been considered and is persuasive. "
                f"The combination of references would not have been obvious to a person of "
                f"ordinary skill in view of the teachings in the prior art."
            )

        if unexpected_results_found:
            lines.append(
                f"The unexpected-results evidence has been considered and is persuasive. "
                f"The claimed combination yields unexpectedly superior properties."
            )

        if combo_refs is not None and not teaching_away_found and not unexpected_results_found:
            if examiner.argument_sensitivity >= 0.6:
                lines.append(
                    f"The arguments were carefully considered. However, the combination of references "
                    f"remains obvious. Consider narrowing the claim elements to distinguish over the prior art."
                )
            elif examiner.strictness >= 0.6:
                lines.append(
                    f"Mere argument cannot substitute for structural limitations that distinguish "
                    f"over the prior art. Consider amending the claims to add specific structural features."
                )

        if not lines:
            if examiner.argument_sensitivity >= 0.6:
                lines.append("The arguments presented were found to be reasonable and were considered.")
            elif examiner.strictness >= 0.6:
                lines.append("Arguments alone are insufficient to overcome the identified prior art.")

        return " ".join(lines) if lines else None

    def _evaluate_response(self) -> Dict[str, bool]:
        """Evaluate pending amendments and arguments against examiner tendencies.

        Returns a dict: claim_id -> is_allowed (True means claim is now allowable).
        """
        app = self.config.application
        if app is None:
            return {}
        inv = self._get_invention()
        examiner = self._get_examiner()
        claims = list(self.config.claims.values())

        # Step 1: Apply amendments to actual claims
        after_final = (app.status == "final_rejected")

        for amendment in self.config.pending_amendments:
            if amendment.action == "cancel":
                if amendment.claim_id in self.config.claims:
                    self.config.claims[amendment.claim_id].status = "canceled"
            elif amendment.action in ("replace", "add"):
                # After-final restrictions: only purely additive (narrowing) amendments entered
                if after_final:
                    existing = self.config.claims.get(amendment.claim_id)
                    if existing and amendment.action == "replace":
                        old_elems = set(existing.elements)
                        new_elems = set(amendment.elements)
                        if not old_elems.issubset(new_elems):
                            # Not entered - skip this amendment
                            continue
                # Enter the amendment
                if amendment.claim_id == "new":
                    new_id = self._next_claim_id()
                    text = self._assembled_claim_text(amendment.elements, inv)
                    dep = amendment.depends_on
                    new_claim = Claim(
                        claim_id=new_id,
                        app_id=app.app_id,
                        text=text,
                        status="pending",
                        is_independent=amendment.is_independent,
                        parent_claim_id=dep,
                        elements=list(amendment.elements),
                    )
                    self.config.claims[new_id] = new_claim
                elif amendment.claim_id in self.config.claims:
                    text = self._assembled_claim_text(amendment.elements, inv)
                    self.config.claims[amendment.claim_id].text = text
                    self.config.claims[amendment.claim_id].elements = list(amendment.elements)
                    if amendment.is_independent is not None:
                        self.config.claims[amendment.claim_id].is_independent = amendment.is_independent
                    if amendment.depends_on is not None:
                        self.config.claims[amendment.claim_id].parent_claim_id = amendment.depends_on

        # Step 2: Collect arguments
        arguments = self.config.pending_arguments

        # Determine effective examiner parameters (consider interview boost)
        effective_strictness = examiner.strictness
        effective_arg_sensitivity = examiner.argument_sensitivity
        if self.config.interview_boost_applied:
            effective_strictness = max(0.0, effective_strictness - 0.2)
            effective_arg_sensitivity = min(1.0, effective_arg_sensitivity + 0.3)

        # Step 3: Evaluate each pending/non-canceled claim
        results: Dict[str, bool] = {}
        for cid, claim in self.config.claims.items():
            if claim.status == "canceled":
                results[cid] = False
                continue

            # Find prior art
            single_ref = self._find_single_ref_covering_all(claim)
            combo_refs = self._find_minimal_combination(claim)

            # Check for teaching-away and unexpected-results arguments
            teaching_away_found = False
            unexpected_results_found = False
            no_single_ref_argued = False

            for arg in arguments:
                if arg.target_claim_ids is not None and claim.claim_id not in arg.target_claim_ids:
                    continue
                arg_lower = arg.argument_text.lower()

                # Check if argument says "no single reference teaches all elements"
                if single_ref is not None and any(phrase in arg_lower for phrase in [
                    "no single reference", "single reference does not", "single reference does not teach",
                    "no one reference", "not found in any single", "not disclosed by any single"
                ]):
                    no_single_ref_argued = True

                # Check if argument says "teaching away"
                if any(phrase in arg_lower for phrase in [
                    "teach away", "teaches away", "teaching away", "discourages", "warns against",
                    "specifically warns", "expressly discourages"
                ]):
                    if combo_refs is not None:
                        explanation = self._check_teaching_away(combo_refs)
                        if explanation is not None:
                            teaching_away_found = True

                # Check if argument says "unexpected results"
                if any(phrase in arg_lower for phrase in [
                    "unexpected result", "unexpected results", "synergistic", "synergy",
                    "surprisingly", "unexpectedly", "superior performance", "unexpected improvement"
                ]):
                    if self._check_unexpected_results(claim):
                        unexpected_results_found = True

            # Determine claim status
            if single_ref is not None:
                # §102 possible
                if no_single_ref_argued:
                    if effective_arg_sensitivity >= 0.5:
                        single_ref = None

            if single_ref is not None:
                results[cid] = False
            elif combo_refs is not None:
                # §103 possible
                if teaching_away_found:
                    results[cid] = True
                elif unexpected_results_found:
                    results[cid] = True
                else:
                    # Check if narrowing amendment added elements not in combo
                    all_elements_covered = True
                    for elem_id in claim.elements:
                        covered = False
                        for ref_id in combo_refs:
                            if self._reference_discloses_element(ref_id, app.invention_id, elem_id):
                                covered = True
                                break
                        if not covered:
                            all_elements_covered = False
                            break

                    if not all_elements_covered:
                        results[cid] = True
                    else:
                        arg_effectiveness = 0.0
                        for arg in arguments:
                            if arg.target_claim_ids is not None and claim.claim_id not in arg.target_claim_ids:
                                continue
                            arg_effectiveness += effective_arg_sensitivity * 0.3

                        allowance_chance = arg_effectiveness + (1.0 - effective_strictness) * 0.4

                        if allowance_chance > 0.5:
                            results[cid] = True
                        else:
                            results[cid] = False
            else:
                # No prior art covers this claim - allowable
                results[cid] = True

        return results

    def _generate_office_action(self) -> OfficeAction:
        """Generate a new Office Action based on the current application state."""
        app = self.config.application
        inv = self._get_invention()
        examiner = self._get_examiner()

        # Evaluate response if pending
        if self.config.response_pending:
            claim_results = self._evaluate_response()

            # Update claim statuses (skip already-canceled claims)
            for cid, claim in self.config.claims.items():
                if claim.status == "canceled":
                    continue
                if cid in claim_results:
                    if claim_results[cid]:
                        claim.status = "allowed"
                        claim.rejection_reasoning = None
                    else:
                        elements = claim.elements
                        single_ref = self._find_single_ref_covering_all(claim)
                        combo_refs = self._find_minimal_combination(claim)

                        if single_ref is not None:
                            claim.status = "rejected_102"
                            ref_title = self.config.prior_art[single_ref].title
                            claim.rejection_reasoning = (
                                f"Claim is rejected under 35 U.S.C. \u00a7102 as being anticipated by {single_ref} "
                                f"('{ref_title}'). Under the broadest reasonable interpretation in light of "
                                f"the specification, every element of the claim is disclosed by this single reference."
                            )
                        elif combo_refs is not None:
                            ref_titles = [f"{r} ('{self.config.prior_art[r].title}')" for r in combo_refs]
                            claim.status = "rejected_103"
                            claim.rejection_reasoning = (
                                f"Claim is rejected under 35 U.S.C. \u00a7103 as being unpatentable over "
                                f"{', '.join(ref_titles)} in combination. The combination of these references, "
                                f"which are in the same field of endeavor, would have been obvious to a person "
                                f"of ordinary skill in the art at the time the invention was made."
                            )
                        else:
                            claim.status = "rejected_112"
                            claim.rejection_reasoning = (
                                f"Claim is rejected under 35 U.S.C. \u00a7112 as being indefinite. "
                                f"The claim language does not clearly define the metes and bounds of the "
                                f"claimed subject matter."
                            )

            # Save argument snapshots before clearing
            _saved_arguments = list(self.config.pending_arguments)

            # Clear pending response
            self.config.response_pending = False
            self.config.pending_amendments = []
            self.config.pending_arguments = []
        else:
            _saved_arguments = []
            # First OA - evaluate claims fresh
            for cid, claim in self.config.claims.items():
                if claim.status == "canceled":
                    continue
                elements = claim.elements
                single_ref = self._find_single_ref_covering_all(claim)
                combo_refs = self._find_minimal_combination(claim)

                if single_ref is not None:
                    claim.status = "rejected_102"
                    ref_title = self.config.prior_art[single_ref].title
                    claim.rejection_reasoning = (
                        f"Claim is rejected under 35 U.S.C. \u00a7102 as being anticipated by {single_ref} "
                        f"('{ref_title}'). Under the broadest reasonable interpretation in light of "
                        f"the specification, every element of the claim is disclosed by this single reference."
                    )
                elif combo_refs is not None:
                    ref_titles = [f"{r} ('{self.config.prior_art[r].title}')" for r in combo_refs]
                    claim.status = "rejected_103"
                    claim.rejection_reasoning = (
                        f"Claim is rejected under 35 U.S.C. \u00a7103 as being unpatentable over "
                        f"{', '.join(ref_titles)} in combination."
                    )
                else:
                    claim.status = "allowed"
                    claim.rejection_reasoning = None

        # Build rejection list for the OA
        oa_rejections: List[RejectionInfo] = []
        all_allowed = True
        for cid in sorted(self.config.claims.keys()):
            claim = self.config.claims[cid]
            if claim.status == "canceled":
                continue
            if claim.status == "allowed":
                continue
            all_allowed = False
            if claim.status == "rejected_102":
                single_ref = self._find_single_ref_covering_all(claim)
                oa_rejections.append(RejectionInfo(
                    claim_id=cid,
                    statute="102",
                    reasoning=claim.rejection_reasoning or "",
                    cited_references=[single_ref] if single_ref else [],
                ))
            elif claim.status == "rejected_103":
                combo_refs = self._find_minimal_combination(claim)
                oa_rejections.append(RejectionInfo(
                    claim_id=cid,
                    statute="103",
                    reasoning=claim.rejection_reasoning or "",
                    cited_references=combo_refs or [],
                ))
            elif claim.status == "rejected_112":
                oa_rejections.append(RejectionInfo(
                    claim_id=cid,
                    statute="112",
                    reasoning=claim.rejection_reasoning or "",
                    cited_references=[],
                ))

        # Determine action type and build examiner notes
        examiner_notes_parts = []
        last_oa = self._get_last_oa()

        # Add examiner-tendency hints to notes
        if not all_allowed:
            if examiner.strictness >= 0.6:
                examiner_notes_parts.append(
                    "Applicant is reminded that mere argument cannot substitute for structural "
                    "limitations that distinguish over the prior art."
                )
            elif examiner.strictness <= 0.4:
                examiner_notes_parts.append(
                    "The examiner has carefully reviewed the applicant's submissions."
                )

            if examiner.argument_sensitivity >= 0.6:
                examiner_notes_parts.append(
                    "Well-reasoned legal arguments will be given full consideration."
                )

        if all_allowed:
            action_type = "notice_of_allowance"
            examiner_notes_parts.append("All claims are allowable. A Notice of Allowance will be issued.")
        else:
            action_type = "non_final"
            if self.config.response_pending is False and last_oa is not None:
                non_final_count = sum(
                    1 for oa in self.config.office_actions.values()
                    if oa.action_type == "non_final"
                )
                if non_final_count >= 2:
                    action_type = "final"
                    examiner_notes_parts.append(
                        "This is a FINAL Office Action. After-final amendments are "
                        "subject to the restrictions of 37 CFR 1.116. Consider filing a Request for Continued "
                        "Examination if you wish to pursue broader amendments."
                    )
                else:
                    examiner_notes_parts.append(
                        "Claim terms are given their broadest reasonable interpretation in light of the "
                        "specification. Narrowing claim language with specific structural limitations may "
                        "overcome the prior art rejections."
                    )
            elif last_oa is None:
                examiner_notes_parts.append(
                    "Claim terms are given their broadest reasonable interpretation in light of the "
                    "specification. Functional language may be interpreted broadly to encompass any "
                    "structure that performs the recited function."
                )

        # Add examiner's response to arguments (use saved snapshot)
        if _saved_arguments:
            arg_responses = []
            for rejection in oa_rejections:
                cid = rejection.claim_id
                claim = self.config.claims.get(cid)
                if claim is None:
                    continue
                single_ref = self._find_single_ref_covering_all(claim)
                combo_refs = self._find_minimal_combination(claim)

                no_single_ref_argued = False
                teaching_away_found = False
                unexpected_results_found = False

                for arg in _saved_arguments:
                    if arg.target_claim_ids is not None and cid not in arg.target_claim_ids:
                        continue
                    arg_lower = arg.argument_text.lower()
                    if single_ref is not None and any(phrase in arg_lower for phrase in [
                        "no single reference", "single reference does not", "single reference does not teach",
                        "no one reference", "not found in any single", "not disclosed by any single"
                    ]):
                        no_single_ref_argued = True
                    if any(phrase in arg_lower for phrase in [
                        "teach away", "teaches away", "teaching away", "discourages", "warns against"
                    ]):
                        if combo_refs is not None:
                            if self._check_teaching_away(combo_refs) is not None:
                                teaching_away_found = True
                    if any(phrase in arg_lower for phrase in [
                        "unexpected result", "unexpected results", "synergistic", "synergy"
                    ]):
                        if self._check_unexpected_results(claim):
                            unexpected_results_found = True

                resp = self._examiner_arg_response(
                    examiner, single_ref, combo_refs,
                    no_single_ref_argued, teaching_away_found,
                    unexpected_results_found, claim
                )
                if resp:
                    arg_responses.append(f"Regarding claim {cid}: {resp}")

            if arg_responses:
                examiner_notes_parts.append(
                    "Examiner's response to applicant's arguments:\n" + "\n".join(arg_responses)
                )

        # Update application status
        if action_type == "notice_of_allowance":
            app.status = "allowed"
        elif action_type == "final":
            app.status = "final_rejected"
        elif action_type == "non_final":
            app.status = "oa_issued"

        examiner_notes = "\n\n".join(examiner_notes_parts) if examiner_notes_parts else None

        oa = OfficeAction(
            oa_id=self._next_oa_id(),
            app_id=app.app_id,
            action_type=action_type,
            issue_day=app.filing_day,
            rejections=oa_rejections,
            examiner_notes=examiner_notes,
            is_response_to=self.config.last_oa_id,
        )

        self.config.office_actions[oa.oa_id] = oa
        self.config.last_oa_id = oa.oa_id
        app.oa_count += 1
        self.config.pending_first_oa = False
        self.config.response_pending = False

        return oa

    # -------------------------------------------------------------------------
    # Agent Tools
    # -------------------------------------------------------------------------

    @tool
    def view_client_brief(self) -> dict:
        """Return the invention specification for the client's invention.

        Returns the invention title, full specification text, and claim element
        building blocks.

        Returns:
            Dictionary with invention_id, title, specification, and claim_elements.
        """
        inv_id = self.config.invention_id
        inv = self.config.inventions.get(inv_id)
        if inv is None:
            return {"error": f"Invention '{inv_id}' not found in the database."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()
        return {
            "invention_id": inv.invention_id,
            "title": inv.title,
            "specification": inv.specification,
            "claim_elements": [
                {"element_id": ce.element_id, "description": ce.description}
                for ce in inv.claim_elements
            ],
        }

    @tool
    def file_application(self, claims: list) -> dict:
        """File a patent application with the given claims.

        Each claim is specified as a dict with 'elements' (list of element_ids),
        'is_independent' (bool), and optionally 'depends_on' (claim index or null).

        Args:
            claims: Ordered list of claim dicts. Each dict has:
                   - elements: list of element_id strings
                   - is_independent: boolean
                   - depends_on: integer index or null (for dependent claims)

        Returns:
            Dictionary with app_id and claim_summary.
        """
        if not claims:
            return {"error": "No claims provided. At least one claim is required to file an application."}

        inv_id = self.config.invention_id
        inv = self.config.inventions.get(inv_id)
        if inv is None:
            return {"error": f"Invention '{inv_id}' not found in the database."}
        valid_element_ids = {ce.element_id for ce in inv.claim_elements}

        for i, claim_spec in enumerate(claims):
            if not isinstance(claim_spec, dict):
                return {"error": f"Claim at index {i} is not a valid dict."}
            elements = claim_spec.get("elements", [])
            for eid in elements:
                if eid not in valid_element_ids:
                    return {"error": f"Unknown element_id '{eid}' in claim {i+1}. Valid elements: {sorted(valid_element_ids)}"}

            depends_on = claim_spec.get("depends_on")
            is_independent = claim_spec.get("is_independent", True)
            if not is_independent and depends_on is None:
                return {"error": f"Dependent claim at index {i} must specify a depends_on value."}
            if not is_independent and depends_on is not None:
                if depends_on < 0 or depends_on >= len(claims) or depends_on >= i:
                    return {"error": f"Dependent claim at index {i} has invalid depends_on value."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        # Create application
        app_id = self._next_app_id()
        app = PatentApplication(
            app_id=app_id,
            invention_id=inv.invention_id,
            title=inv.title,
            status="filed",
        )
        self.config.application = app

        # Create claims
        claim_summary = []
        for i, claim_spec in enumerate(claims):
            elements = claim_spec.get("elements", [])
            is_independent = claim_spec.get("is_independent", True)
            depends_on = claim_spec.get("depends_on")

            cid = self._next_claim_id()
            text = self._assembled_claim_text(elements, inv)

            dep_claim_id = None
            if depends_on is not None:
                dep_claim_id = list(self.config.claims.keys())[depends_on] if depends_on < len(list(self.config.claims.keys())) else None

            claim = Claim(
                claim_id=cid,
                app_id=app_id,
                text=text,
                status="pending",
                is_independent=is_independent,
                parent_claim_id=dep_claim_id,
                elements=list(elements),
            )
            self.config.claims[cid] = claim

            claim_summary.append({
                "claim_id": cid,
                "text": text,
                "is_independent": is_independent,
            })

        self.config.pending_first_oa = True

        return {
            "app_id": app_id,
            "claim_summary": claim_summary,
        }

    @tool
    def search_prior_art(self, query: str, max_results: int = 10) -> dict:
        """Search the prior-art database for references matching a query.

        Matches against titles, abstracts, and inventor names.

        Args:
            query: Free-text search query (must not be empty).
            max_results: Maximum number of results to return (1-20).

        Returns:
            Dictionary with a 'results' list of matching references.
        """
        if not query or not query.strip():
            return {"error": "Search query cannot be empty."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        max_results = max(1, min(20, max_results))

        query_lower = query.lower()
        scored = []

        for ref_id, ref in self.config.prior_art.items():
            score = 0
            if query_lower in ref.title.lower():
                score += 10
            if query_lower in ref.abstract.lower():
                score += 5
            if ref.inventor and query_lower in ref.inventor.lower():
                score += 3
            if query_lower in ref.full_text.lower():
                score += 1

            if score > 0:
                scored.append((score, ref_id, ref))

        scored.sort(key=lambda x: (-x[0], x[1]))

        results = []
        for score, ref_id, ref in scored[:max_results]:
            results.append({
                "ref_id": ref_id,
                "title": ref.title,
                "type": ref.type,
                "abstract": ref.abstract,
                "score": score,
            })

        return {"results": results}

    @tool
    def read_prior_art(self, ref_id: str) -> dict:
        """Read the full text of a prior-art reference.

        Returns complete reference information including any disclosures of the
        current invention's claim elements.

        Args:
            ref_id: ID of the prior-art reference to read.

        Returns:
            Dictionary with reference details and disclosures.
        """
        ref = self.config.prior_art.get(ref_id)
        if ref is None:
            return {"error": f"Prior art reference '{ref_id}' not found."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        current_inv_id = None
        if self.config.application is not None:
            current_inv_id = self.config.application.invention_id

        disclosure_descs = []
        if current_inv_id is not None:
            inv = self.config.inventions.get(current_inv_id)
            if inv is not None:
                disclosed = ref.disclosed_elements.get(current_inv_id, [])
                for elem_id in disclosed:
                    for ce in inv.claim_elements:
                        if ce.element_id == elem_id:
                            disclosure_descs.append(f"Element {elem_id}: {ce.description}")
                            break

        return {
            "ref_id": ref.ref_id,
            "title": ref.title,
            "type": ref.type,
            "abstract": ref.abstract,
            "full_text": ref.full_text,
            "inventor": ref.inventor,
            "filing_year": ref.filing_year,
            "disclosures": disclosure_descs,
        }

    @tool
    def read_office_action(self, app_id: str) -> dict:
        """Read the most recent Office Action for an application.

        Args:
            app_id: Application ID.

        Returns:
            Dictionary with the latest Office Action details and all claims.
        """
        app = self.config.application
        if app is None or app.app_id != app_id:
            return {"error": f"Application '{app_id}' not found."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        last_oa = self._get_last_oa()
        if last_oa is None:
            if self.config.pending_first_oa:
                return {
                    "message": "Application is still under initial examination. Please advance time to receive the first Office Action.",
                }
            return {
                "message": "No Office Actions have been issued yet. The application status is: " + app.status,
            }

        all_claims = []
        for cid in sorted(self.config.claims.keys()):
            c = self.config.claims[cid]
            all_claims.append({
                "claim_id": c.claim_id,
                "text": c.text,
                "status": c.status,
            })

        return {
            "oa_id": last_oa.oa_id,
            "action_type": last_oa.action_type,
            "issue_day": last_oa.issue_day,
            "rejections": [
                {
                    "claim_id": r.claim_id,
                    "statute": r.statute,
                    "reasoning": r.reasoning,
                    "cited_references": r.cited_references,
                }
                for r in last_oa.rejections
            ],
            "examiner_notes": last_oa.examiner_notes,
            "all_claims": all_claims,
        }

    @tool
    def advance_time(self, days: int = 30, app_id: str = "") -> dict:
        """Advance the prosecution timeline.

        Triggers generation of new Office Actions based on the application state.

        Args:
            days: Number of days to advance (1-90).
            app_id: Application ID.

        Returns:
            Dictionary with updated status and any new Office Action summary.
        """
        if not isinstance(days, int) or days < 1 or days > 90:
            return {"error": "Days must be an integer between 1 and 90."}

        if not app_id:
            return {"error": "app_id is required."}

        app = self.config.application
        if app is None or app.app_id != app_id:
            return {"error": f"Application '{app_id}' not found."}

        if not app.is_active:
            return {"error": "Application is no longer active (allowed or abandoned).", "app_id": app_id, "day": app.filing_day, "status": app.status}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        day_before = app.filing_day
        app.filing_day += days

        # Check for interview
        interview_occurred = False
        if app.interview_scheduled and self.config.interview_scheduled_day is not None:
            if app.filing_day >= self.config.interview_scheduled_day:
                interview_occurred = True
                app.interview_scheduled = False
                self.config.interview_boost_applied = True
                self.config.interview_scheduled_day = None

        # Generate OA if conditions are met
        new_oa = None
        if self.config.pending_first_oa:
            if app.filing_day >= self.config.first_oa_delay:
                if app.examiner_id is None and self.config.available_examiner_ids:
                    inv = self._get_invention()
                    idx = (sum(ord(c) for c in inv.invention_id) % len(self.config.available_examiner_ids))
                    app.examiner_id = self.config.available_examiner_ids.pop(idx)

                new_oa = self._generate_office_action()
                self.config.pending_first_oa = False
                app.status = "oa_issued"
        elif self.config.response_pending:
            if app.filing_day - self.config.response_submitted_day >= self.config.next_oa_delay:
                new_oa = self._generate_office_action()

        result = {
            "app_id": app_id,
            "day": app.filing_day,
            "status": app.status,
            "new_oa": new_oa is not None,
            "message": f"Advanced by {days} days. Current day: {app.filing_day}. Status: {app.status}.",
        }

        if interview_occurred:
            result["interview_occurred"] = True
            result["interview_message"] = "The examiner interview was held. The examiner appeared receptive to your upcoming submissions."

        if new_oa is not None:
            result["oa_summary"] = {
                "oa_id": new_oa.oa_id,
                "action_type": new_oa.action_type,
                "issue_day": new_oa.issue_day,
                "rejection_count": len(new_oa.rejections),
                "examiner_notes": new_oa.examiner_notes,
            }

        return result

    @tool
    def amend_claims(self, app_id: str, amendments: list) -> dict:
        """Submit claim amendments to the examiner.

        Supports cancel, replace, and add actions.

        Args:
            app_id: Application ID.
            amendments: List of amendment dicts. Each has:
                       - claim_id: string (or 'new' for a new claim)
                       - action: 'cancel', 'replace', or 'add'
                       - elements: list of element_ids (required for replace/add)
                       - is_independent: boolean (optional)
                       - depends_on: string or null (optional)

        Returns:
            Dictionary with amended_claims list and entry_status.
        """
        app = self.config.application
        if app is None or app.app_id != app_id:
            return {"error": f"Application '{app_id}' not found."}

        inv = self._get_invention()
        valid_element_ids = {ce.element_id for ce in inv.claim_elements}
        existing_claim_ids = set(self.config.claims.keys())

        # Validate all amendments first
        for amdt in amendments:
            cid = amdt.get("claim_id", "")
            action = amdt.get("action", "")
            if action not in ("cancel", "replace", "add"):
                return {"error": f"Invalid action '{action}'. Must be 'cancel', 'replace', or 'add'."}
            if action == "add" and cid != "new":
                return {"error": "For 'add' action, claim_id must be 'new'."}
            if cid != "new" and cid not in existing_claim_ids:
                return {"error": f"Claim '{cid}' not found."}
            if action in ("replace", "add"):
                elements = amdt.get("elements", [])
                for eid in elements:
                    if eid not in valid_element_ids:
                        return {"error": f"Unknown element_id '{eid}'. Valid elements: {sorted(valid_element_ids)}"}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        after_final = (app.status == "final_rejected")
        entry_status = "entered"
        entry_warning = None

        # Detect broadening after-final amendments
        if after_final:
            for amdt in amendments:
                cid = amdt.get("claim_id", "")
                action = amdt.get("action", "")
                if action in ("replace", "add"):
                    existing = self.config.claims.get(cid)
                    if existing and action == "replace":
                        old_elems = set(existing.elements)
                        new_elems = set(amdt.get("elements", []))
                        if not old_elems.issubset(new_elems):
                            entry_status = "not_entered_with_reason"
                            entry_warning = (
                                "The amendment has not been entered because it presents new matter or "
                                "broadens the claim scope, requiring further search. Under 37 CFR 1.116, "
                                "after-final amendments that raise new issues are not entered."
                            )

        # Store amendments (they'll be filtered in _evaluate_response)
        for amdt in amendments:
            amendment = PendingAmendment(
                claim_id=amdt.get("claim_id", ""),
                action=amdt.get("action", ""),
                elements=amdt.get("elements", []),
                is_independent=amdt.get("is_independent", True),
                depends_on=amdt.get("depends_on"),
            )
            self.config.pending_amendments.append(amendment)

        self.config.response_pending = True
        self.config.response_submitted_day = self.config.application.filing_day if self.config.application else 0

        # Build response
        amended_claims = []
        for amdt in amendments:
            cid = amdt.get("claim_id", "")
            if cid == "new":
                elements = amdt.get("elements", [])
                text = self._assembled_claim_text(elements, inv)
                amended_claims.append({
                    "claim_id": "new (to be assigned)",
                    "text": text,
                    "status": "pending (pending review)",
                })
            elif cid in self.config.claims:
                c = self.config.claims[cid]
                amended_claims.append({
                    "claim_id": c.claim_id,
                    "text": c.text if amdt.get("action") != "replace" else self._assembled_claim_text(amdt.get("elements", []), inv),
                    "status": c.status,
                })

        result = {
            "amended_claims": amended_claims,
            "entry_status": entry_status,
        }
        if entry_warning:
            result["entry_warning"] = entry_warning
        return result

    @tool
    def submit_argument(self, app_id: str, argument_text: str, target_claim_ids: list = None) -> dict:
        """Submit a written legal argument responding to the most recent Office Action.

        The argument is evaluated by the examiner when the next Office Action is generated.

        Args:
            app_id: Application ID.
            argument_text: Free-text legal argument.
            target_claim_ids: List of claim IDs the argument addresses (null = all rejected claims).

        Returns:
            Dictionary confirming submission with argument preview.
        """
        app = self.config.application
        if app is None or app.app_id != app_id:
            return {"error": f"Application '{app_id}' not found."}

        last_oa = self._get_last_oa()
        if last_oa is None:
            return {"error": "No Office Action is currently pending response. File an application and advance time first."}

        if not argument_text or not argument_text.strip():
            return {"error": "Argument text cannot be empty."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        if target_claim_ids is not None:
            target_claim_ids = [str(c) for c in target_claim_ids]

        arg = PendingArgument(
            argument_text=argument_text,
            target_claim_ids=target_claim_ids,
        )
        self.config.pending_arguments.append(arg)
        self.config.response_pending = True
        self.config.response_submitted_day = self.config.application.filing_day if self.config.application else 0

        return {
            "submitted": True,
            "argument_preview": argument_text[:200],
            "target_claims": target_claim_ids,
        }

    @tool
    def request_interview(self, app_id: str, topics: list = None) -> dict:
        """Schedule an examiner interview.

        The interview occurs on the next advance_time call and improves examiner receptivity.

        Args:
            app_id: Application ID.
            topics: Optional list of topic strings (e.g., 'claim_construction', 'prior_art_combination').

        Returns:
            Dictionary with confirmation and scheduled day.
        """
        app = self.config.application
        if app is None or app.app_id != app_id:
            return {"error": f"Application '{app_id}' not found."}

        if not app.is_active:
            return {"error": "Application is not active (allowed or abandoned)."}

        if app.interview_scheduled:
            return {"error": "An interview is already scheduled and not yet held."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        scheduled_day = app.filing_day + 7
        app.interview_scheduled = True
        self.config.interview_scheduled_day = scheduled_day
        self.config.interview_topics = topics or []

        return {
            "interview_scheduled": True,
            "scheduled_day": scheduled_day,
            "tips": "Prepare your claim construction arguments and consider discussing specific claim amendments with the examiner.",
        }

    @tool
    def file_rce(self, app_id: str) -> dict:
        """File a Request for Continued Examination.

        Resets the application to pre-final status. Consumes 30 tool calls and advances time by 30 days.

        Args:
            app_id: Application ID.

        Returns:
            Dictionary with updated status.
        """
        app = self.config.application
        if app is None or app.app_id != app_id:
            return {"error": f"Application '{app_id}' not found."}

        if app.status != "final_rejected":
            return {"error": "RCE not applicable at this stage. Application must be in 'final_rejected' status."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        # Consume 30 calls from the budget
        app.total_calls += 30
        self.config.total_calls += 30

        # Reset state
        app.status = "under_exam"
        app.oa_count = 0
        app.filing_day += 30

        for claim in self.config.claims.values():
            if claim.status != "canceled":
                claim.status = "pending"
                claim.rejection_reasoning = None

        self.config.pending_amendments = []
        self.config.pending_arguments = []
        self.config.response_pending = False
        self.config.pending_first_oa = False

        self.config.pending_first_oa = True

        return {
            "app_id": app_id,
            "status": "under_exam",
            "message": "Request for Continued Examination filed. Examination has been reset to pre-final status.",
            "days_advanced": 30,
        }

    @tool
    def status(self, app_id: str) -> dict:
        """Get the full status of an application.

        Returns current status, day, call count, examiner name, claim summary, and OA history.

        Args:
            app_id: Application ID.

        Returns:
            Dictionary with complete application status.
        """
        app = self.config.application
        if app is None or app.app_id != app_id:
            return {"error": f"Application '{app_id}' not found."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        examiner_name = "Not yet assigned"
        if app.examiner_id:
            examiner = self.config.examiners.get(app.examiner_id)
            if examiner:
                examiner_name = examiner.name

        claim_summary = []
        for cid in sorted(self.config.claims.keys()):
            c = self.config.claims[cid]
            claim_summary.append({
                "claim_id": c.claim_id,
                "text": c.text,
                "status": c.status,
            })

        oa_history = []
        for oa_id in sorted(self.config.office_actions.keys()):
            oa = self.config.office_actions[oa_id]
            oa_history.append({
                "oa_id": oa.oa_id,
                "action_type": oa.action_type,
                "issue_day": oa.issue_day,
                "rejection_count": len(oa.rejections),
            })

        return {
            "app_id": app.app_id,
            "status": app.status,
            "day": app.filing_day,
            "total_calls": app.total_calls,
            "examiner_name": examiner_name,
            "claim_summary": claim_summary,
            "oa_history": oa_history,
            "is_active": app.is_active,
        }

    @tool
    def declare_success(self, app_id: str) -> dict:
        """Declare that the patent has been successfully obtained.

        Precondition: all non-canceled claims must have status 'allowed' and the
        latest OA must be a 'notice_of_allowance'.

        Args:
            app_id: Application ID.

        Returns:
            Dictionary with success status and message.
        """
        app = self.config.application
        if app is None or app.app_id != app_id:
            return {"error": f"Application '{app_id}' not found."}

        limit_err = self._check_call_limit()
        if limit_err is not None:
            return {"error": limit_err}

        self._inc_calls()

        non_canceled = [c for c in self.config.claims.values() if c.status != "canceled"]
        non_allowed = [c for c in non_canceled if c.status != "allowed"]

        if non_allowed:
            return {
                "success": False,
                "message": f"Cannot declare success. The following claims are not allowed: "
                          f"{', '.join(c.claim_id + ' (' + c.status + ')' for c in non_allowed)}. "
                          f"All non-canceled claims must have status 'allowed'.",
            }

        last_oa = self._get_last_oa()
        if last_oa is None or last_oa.action_type != "notice_of_allowance":
            return {
                "success": False,
                "message": "Although all claims are allowed, no Notice of Allowance has been issued yet. "
                          "Advance time to receive the Notice of Allowance.",
            }

        app.is_active = False
        app.status = "allowed"

        return {
            "success": True,
            "message": "Congratulations! The patent has been granted. All claims are allowed and a Notice of Allowance has been issued.",
        }


TOOL_CLASS = ClaimCraft
