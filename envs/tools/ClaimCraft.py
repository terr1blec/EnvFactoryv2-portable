"""
ClaimCraft — a Patent Prosecution simulation environment.

The agent plays a patent applicant trying to obtain a granted patent by
discovering hidden patentability standards through repeated cycles of
filing claims, reading office actions, searching prior art, and crafting responses.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# 1. Reference Data  (constants — all deterministic, no randomness)
# ---------------------------------------------------------------------------

INVENTION_POOL = {
    "INV-001": {
        "title": "Self-Stabilizing Drone Landing Gear",
        "specification": (
            "The present invention relates to a self-stabilizing landing gear system for unmanned aerial vehicles (UAVs). "
            "The system comprises a landing skid assembly attached to the drone fuselage, a gyroscopic stabilization mechanism "
            "that actively counteracts tilt during landing, a terrain-sensing LIDAR array that maps the landing surface in "
            "real time, adaptive leg extension actuators that adjust each leg independently based on terrain data, and a "
            "microcontroller executing a terrain-matching algorithm that coordinates the gyroscope and actuators to achieve "
            "a stable landing on uneven surfaces. The closed-loop system continuously reads LIDAR data, computes optimal leg "
            "positions, and commands the actuators while the gyroscope maintains orientation."
        ),
        "claim_elements": [
            {"element_id": "E1", "description": "a landing skid assembly", "is_essential": True, "prior_art_coverage": ["US-1004"]},
            {"element_id": "E2", "description": "a gyroscopic stabilization mechanism", "is_essential": True, "prior_art_coverage": ["US-1005"]},
            {"element_id": "E3", "description": "a terrain-sensing LIDAR array", "is_essential": True, "prior_art_coverage": ["US-1006"]},
            {"element_id": "E4", "description": "an adaptive leg extension actuator", "is_essential": False, "prior_art_coverage": ["US-1004"]},
            {"element_id": "E5", "description": "a microcontroller executing a terrain-matching algorithm", "is_essential": False, "prior_art_coverage": ["US-1006"]},
        ],
        "inventive_concept": "Combination of LIDAR + gyroscopic stabilization + adaptive actuation as a closed-loop system",
    },
    "INV-002": {
        "title": "Smart Irrigation Controller",
        "specification": (
            "The present invention provides a smart irrigation controller that optimizes watering schedules based on "
            "real-time environmental data. The controller includes a programmable watering schedule module that stores "
            "user-defined watering intervals, a weather data receiver that obtains forecast and current conditions from "
            "a remote weather service, a soil moisture sensor interface that reads data from in-ground moisture sensors, "
            "an evapotranspiration calculator that computes water loss using the Penman-Monteith equation based on both "
            "weather and soil data, and a valve actuator controller that opens and closes irrigation valves according to "
            "the computed schedule. By combining real-time soil moisture readings with weather data, the system dynamically "
            "adjusts watering to match actual evapotranspiration rates, avoiding both under- and over-watering."
        ),
        "claim_elements": [
            {"element_id": "E1", "description": "a programmable watering schedule module", "is_essential": True, "prior_art_coverage": ["US-1001"]},
            {"element_id": "E2", "description": "a weather data receiver", "is_essential": True, "prior_art_coverage": ["US-1002"]},
            {"element_id": "E3", "description": "a soil moisture sensor interface", "is_essential": True, "prior_art_coverage": ["US-1003"]},
            {"element_id": "E4", "description": "an evapotranspiration calculator", "is_essential": False, "prior_art_coverage": ["US-1002"]},
            {"element_id": "E5", "description": "a valve actuator controller", "is_essential": False, "prior_art_coverage": ["US-1001"]},
        ],
        "inventive_concept": "Combining real-time soil moisture AND weather data to dynamically compute ET-based schedules",
    },
    "INV-003": {
        "title": "Wearable Fall Detection Device",
        "specification": (
            "The present invention provides a wearable fall detection device that accurately distinguishes falls from "
            "Activities of Daily Living (ADLs). The device comprises a body-worn accelerometer that measures linear acceleration "
            "in three axes, a gyroscope sensor that measures angular velocity, a machine learning classifier that processes "
            "features extracted from the accelerometer and gyroscope signals together with barometric pressure data to classify "
            "events as falls or non-falls, a wireless emergency transceiver that automatically sends an alert when a fall is "
            "detected, and a barometric pressure altimeter that detects sudden changes in altitude indicative of a fall event. "
            "The machine learning classifier is trained on a dataset of labeled fall and ADL events and fuses multi-sensor "
            "data including barometric altitude changes to achieve high accuracy with low false alarm rates."
        ),
        "claim_elements": [
            {"element_id": "E1", "description": "a body-worn accelerometer", "is_essential": True, "prior_art_coverage": ["US-1007"]},
            {"element_id": "E2", "description": "a gyroscope sensor", "is_essential": True, "prior_art_coverage": ["US-1008"]},
            {"element_id": "E3", "description": "a machine learning classifier", "is_essential": True, "prior_art_coverage": ["US-1009"]},
            {"element_id": "E4", "description": "a wireless emergency transceiver", "is_essential": False, "prior_art_coverage": ["US-1010"]},
            {"element_id": "E5", "description": "a barometric pressure altimeter", "is_essential": False, "prior_art_coverage": []},
        ],
        "inventive_concept": "ML classifier fusing accelerometer + gyroscope + barometric data to distinguish falls from ADLs",
    },
    "INV-004": {
        "title": "Biodegradable Food Packaging Composite",
        "specification": (
            "The present invention provides a biodegradable food packaging composite material that extends shelf life while "
            "being fully compostable. The composite comprises a cellulose fiber base layer that provides structural support, "
            "a chitosan antimicrobial coating that inhibits microbial growth on the food contact surface, a beeswax moisture "
            "barrier that prevents water vapor transmission, a PLA (polylactic acid) reinforcement mesh that adds mechanical "
            "strength, and a timed-release rosemary oil preservative that gradually releases natural antioxidants to prevent "
            "oxidative spoilage. The combination of chitosan, beeswax, and rosemary oil produces a synergistic antimicrobial "
            "and antioxidant effect that significantly outperforms any single component. The entire composite degrades in "
            "industrial composting facilities within 90 days."
        ),
        "claim_elements": [
            {"element_id": "E1", "description": "a cellulose fiber base layer", "is_essential": True, "prior_art_coverage": ["US-1011"]},
            {"element_id": "E2", "description": "a chitosan antimicrobial coating", "is_essential": True, "prior_art_coverage": ["US-1012"]},
            {"element_id": "E3", "description": "a beeswax moisture barrier", "is_essential": True, "prior_art_coverage": ["US-1013"]},
            {"element_id": "E4", "description": "a PLA reinforcement mesh", "is_essential": False, "prior_art_coverage": ["US-1011"]},
            {"element_id": "E5", "description": "a timed-release rosemary oil preservative", "is_essential": False, "prior_art_coverage": ["US-1014"]},
        ],
        "inventive_concept": "Specific combination of chitosan + beeswax + PLA + rosemary oil for shelf-stable biodegradable packaging",
    },
    "INV-005": {
        "title": "Remote Patient Medication Dispenser",
        "specification": (
            "The present invention provides a secure remote medication dispenser for controlled substances that ensures "
            "patient identity and prevents diversion. The device includes a secure medication cartridge receptacle that "
            "accepts pre-filled medication cartridges and locks them in place, a programmable dispensing timer that releases "
            "doses at prescribed intervals, a biometric patient identifier that uses fingerprint or vein pattern recognition "
            "to verify the patient's identity before dispensing, a cellular network transceiver that sends confirmation "
            "messages to a remote monitoring center each time a dose is dispensed, and a tamper-evident seal sensor that "
            "detects any attempt to forcibly open the cartridge receptacle. The combination of biometric verification, "
            "tamper detection, and cellular confirmation enables safe remote dispensing of controlled substances while "
            "meeting regulatory compliance requirements."
        ),
        "claim_elements": [
            {"element_id": "E1", "description": "a secure medication cartridge receptacle", "is_essential": True, "prior_art_coverage": ["US-1015"]},
            {"element_id": "E2", "description": "a programmable dispensing timer", "is_essential": True, "prior_art_coverage": ["US-1016"]},
            {"element_id": "E3", "description": "a biometric patient identifier", "is_essential": True, "prior_art_coverage": ["US-1017"]},
            {"element_id": "E4", "description": "a cellular network transceiver", "is_essential": False, "prior_art_coverage": ["US-1018"]},
            {"element_id": "E5", "description": "a tamper-evident seal sensor", "is_essential": False, "prior_art_coverage": ["US-1015"]},
        ],
        "inventive_concept": "Biometric ID + tamper detection + cellular confirmation for controlled-substance remote dispensing",
    },
    "INV-006": {
        "title": "Solar Panel Self-Cleaning Coating",
        "specification": (
            "The present invention provides a self-cleaning coating for solar panels that maintains efficiency by preventing "
            "dust and grime accumulation. The coating comprises a hydrophobic SiO2 nanoparticle layer that causes water to "
            "bead and roll off, carrying dirt particles with it, a photocatalytic TiO2 layer that breaks down organic "
            "contaminants when exposed to UV light, a UV-activated self-cleaning mechanism whereby the TiO2 layer generates "
            "reactive oxygen species that decompose organic matter, an anti-reflective surface texturing that increases "
            "light transmission by reducing surface reflections, and a conductive static-dissipation layer that prevents "
            "electrostatic attraction of dust particles. The combination of TiO2 photocatalysis, hydrophobic nanoparticles, "
            "and anti-reflective texturing provides passive self-cleaning without any moving parts or water consumption."
        ),
        "claim_elements": [
            {"element_id": "E1", "description": "a hydrophobic SiO2 nanoparticle layer", "is_essential": True, "prior_art_coverage": ["US-1019"]},
            {"element_id": "E2", "description": "a photocatalytic TiO2 layer", "is_essential": True, "prior_art_coverage": ["US-1020"]},
            {"element_id": "E3", "description": "a UV-activated self-cleaning mechanism", "is_essential": True, "prior_art_coverage": ["US-1020"]},
            {"element_id": "E4", "description": "an anti-reflective surface texturing", "is_essential": False, "prior_art_coverage": []},
            {"element_id": "E5", "description": "a conductive static-dissipation layer", "is_essential": False, "prior_art_coverage": []},
        ],
        "inventive_concept": "Combination of TiO2 photocatalysis + hydrophobic nanoparticles + anti-reflective texturing for passive self-cleaning",
    },
}

PRIOR_ART_POOL = {
    "US-1001": {
        "title": "Microcontroller-Based Irrigation Timer",
        "type": "patent",
        "abstract": "An irrigation control system using a microcontroller to operate watering valves according to a user-programmed schedule, with adjustable start times and duration.",
        "full_text": (
            "A microcontroller-based irrigation timer system is disclosed. The system includes a programmable control module "
            "that receives user input for watering start times, duration, and frequency. A real-time clock module maintains "
            "accurate timekeeping. The microcontroller outputs control signals to solenoid valves that regulate water flow "
            "to individual irrigation zones. The system includes a rain delay feature that suspends watering when rainfall "
            "is detected by an optional rain sensor. The microcontroller can be programmed to execute different schedules "
            "for different days of the week. The system is powered by batteries with a solar charging backup."
            "\n\n"
            "Notably, the system optionally receives input from a rain sensor. However, soil moisture sensors are unreliable "
            "for irrigation scheduling due to spatial variability in soil composition across a typical lawn or field."
        ),
        "inventor": "Smith",
        "filing_year": 2018,
        "disclosed_elements": {"INV-002": ["E1", "E5"]},
        "bri_extension": {"INV-002": ["E2"]},  # "weather data" broadly reads on rain sensor input
    },
    "US-1002": {
        "title": "Weather-Adaptive Irrigation System",
        "type": "patent",
        "abstract": "An irrigation controller that adjusts watering schedules based on received weather forecast data and calculated evapotranspiration rates to optimize water usage.",
        "full_text": (
            "A weather-adaptive irrigation controller is disclosed. The controller receives weather forecast data from a "
            "remote server via a wireless receiver. An evapotranspiration (ET) calculator computes daily water loss using "
            "the Penman-Monteith equation based on temperature, humidity, wind speed, and solar radiation data from the "
            "forecast. The controller adjusts irrigation schedules to replace only the water lost to evapotranspiration, "
            "thereby preventing over-watering. The system interfaces with existing irrigation valve controllers."
            "\n\n"
            "The system relies on weather forecast data for ET calculation. It does not incorporate soil moisture sensors "
            "because such sensors provide only point measurements that do not accurately represent field-wide conditions. "
            "Soil moisture sensors are unreliable for irrigation scheduling due to spatial variability in soil composition "
            "across a typical lawn or field."
        ),
        "inventor": "Patel",
        "filing_year": 2020,
        "disclosed_elements": {"INV-002": ["E2", "E4"]},
        "bri_extension": {"INV-002": ["E1"]},  # "programmable watering schedule module" broadly reads on schedule adjustment
    },
    "US-1003": {
        "title": "Soil Moisture Sensing Probe for Agriculture",
        "type": "patent",
        "abstract": "A soil moisture sensing probe that uses dielectric permittivity measurements to determine volumetric water content, with temperature compensation for accurate readings.",
        "full_text": (
            "A soil moisture sensing probe for agricultural applications is disclosed. The probe uses frequency-domain "
            "reflectometry to measure the dielectric permittivity of the surrounding soil, which is correlated to volumetric "
            "water content. A built-in temperature sensor provides compensation for temperature-dependent variations in "
            "the dielectric measurement. The probe outputs a analog voltage signal proportional to soil moisture content, "
            "which can be read by a data logger or irrigation controller. Multiple probes can be deployed across a field "
            "to provide spatially distributed moisture readings."
        ),
        "inventor": "Zhang",
        "filing_year": 2019,
        "disclosed_elements": {"INV-002": ["E3"]},
        "bri_extension": {},
    },
    "US-1004": {
        "title": "Drone Landing Gear with Shock Absorption",
        "type": "patent",
        "abstract": "A landing gear system for unmanned aerial vehicles featuring hydraulic shock-absorbing struts that deploy upon landing approach and retract during flight.",
        "full_text": (
            "A landing gear assembly for drones is disclosed. The assembly includes multiple leg struts attached to the "
            "drone fuselage, each containing a hydraulic shock absorber. The legs deploy downward upon approach to landing "
            "and retract flush with the fuselage during flight. Each leg includes a passive spring mechanism that provides "
            "some compliance with the landing surface. The legs are controlled by a simple deployment actuator that extends "
            "or retracts all legs simultaneously. The system does not include any terrain sensing or adaptive leg positioning."
        ),
        "inventor": "Jones",
        "filing_year": 2021,
        "disclosed_elements": {"INV-001": ["E1", "E4"]},
        "bri_extension": {},
    },
    "US-1005": {
        "title": "Gyroscopic Stabilization for Aerial Vehicles",
        "type": "patent",
        "abstract": "A gyroscopic stabilization system for aerial vehicles that actively counteracts angular displacement using control moment gyroscopes to maintain orientation.",
        "full_text": (
            "A gyroscopic stabilization system for aerial vehicles is disclosed. The system uses one or more control moment "
            "gyroscopes (CMGs) that generate torque to counteract angular displacement of the vehicle. A feedback control "
            "loop reads vehicle orientation from inertial sensors and commands the CMGs to maintain a desired attitude. "
            "The system is particularly useful during landing when aerodynamic control surfaces lose effectiveness at low "
            "airspeeds. The stabilization system maintains the vehicle in a level orientation during final approach and "
            "touchdown."
        ),
        "inventor": "Kim",
        "filing_year": 2020,
        "disclosed_elements": {"INV-001": ["E2"]},
        "bri_extension": {},
    },
    "US-1006": {
        "title": "LIDAR Terrain Mapping for UAV Navigation",
        "type": "patent",
        "abstract": "A LIDAR-based terrain mapping system for unmanned aerial vehicles that generates real-time elevation maps for autonomous navigation and obstacle avoidance.",
        "full_text": (
            "A LIDAR-based terrain mapping system for UAVs is disclosed. The system includes a rotating LIDAR sensor that "
            "emits laser pulses and measures return times to generate a point cloud of the terrain below. An onboard "
            "processing unit executes a terrain-matching algorithm that correlates the measured point cloud with a stored "
            "digital elevation model to determine the UAV's precise position and altitude above ground. The system is used "
            "for autonomous navigation, obstacle avoidance, and precision landing. The processing unit computes the optimal "
            "landing site based on terrain flatness and clearance."
        ),
        "inventor": "Chen",
        "filing_year": 2019,
        "disclosed_elements": {"INV-001": ["E3", "E5"]},
        "bri_extension": {},
    },
    "US-1007": {
        "title": "Wearable Accelerometer-Based Activity Monitor",
        "type": "patent",
        "abstract": "A wearable device that uses a tri-axial accelerometer to monitor physical activity levels and detect sudden movements, with data logging and wireless reporting.",
        "full_text": (
            "A wearable activity monitor is disclosed. The device contains a tri-axial MEMS accelerometer that measures "
            "linear acceleration in three orthogonal axes. An onboard microprocessor samples the accelerometer at 50 Hz "
            "and computes activity metrics such as step count, calorie expenditure, and activity intensity. The device "
            "can detect sudden movements and falls based on acceleration thresholds. When a possible fall is detected, "
            "the device logs the event and can optionally sound an audible alarm. Data is transmitted wirelessly to a "
            "smartphone application for review."
        ),
        "inventor": "Brown",
        "filing_year": 2018,
        "disclosed_elements": {"INV-003": ["E1"]},
        "bri_extension": {},
    },
    "US-1008": {
        "title": "Gyroscope-Based Gesture Recognition System",
        "type": "patent",
        "abstract": "A gesture recognition system using MEMS gyroscopes to detect angular motion patterns and classify them as predefined gestures for device control.",
        "full_text": (
            "A gesture recognition system using MEMS gyroscopes is disclosed. The system captures angular velocity signals "
            "from a gyroscope and extracts features using time-domain and frequency-domain analysis. A classifier, typically "
            "a support vector machine, identifies predefined gestures from the feature vectors. The system is used for "
            "contactless control of electronic devices. The gyroscope-based approach provides reliable gesture recognition "
            "in well-controlled conditions."
            "\n\n"
            "However, gyroscopes are unsuitable for fall detection due to drift in the angular velocity signal over time, "
            "which accumulates into significant orientation errors. Additionally, gyroscopes alone cannot distinguish between "
            "intentional movements and falls without complementary sensor data."
        ),
        "inventor": "Lee",
        "filing_year": 2020,
        "disclosed_elements": {"INV-003": ["E2"]},
        "bri_extension": {},
    },
    "US-1009": {
        "title": "Neural Network Fall Classifier for Elderly Monitoring",
        "type": "publication",
        "abstract": "A machine learning approach to fall detection using a neural network trained on accelerometer data to classify events as falls or activities of daily living.",
        "full_text": (
            "A neural network-based fall classifier is disclosed. The system uses a convolutional neural network trained "
            "on labeled accelerometer data from elderly subjects performing both falls (on crash mats) and normal activities "
            "of daily living (walking, sitting, bending, etc.). The neural network achieves 95% sensitivity and 98% "
            "specificity in distinguishing falls from non-falls. The classifier processes windows of accelerometer data "
            "and outputs a fall probability score. Features are automatically learned by the network rather than manually "
            "engineered."
        ),
        "inventor": "Wang",
        "filing_year": 2021,
        "disclosed_elements": {"INV-003": ["E3"]},
        "bri_extension": {"INV-003": ["E1"]},  # "machine learning classifier" broadly covers accelerometer-based classification
    },
    "US-1010": {
        "title": "Wireless Emergency Alert Wearable",
        "type": "patent",
        "abstract": "A wearable emergency alert device with a wireless transceiver that sends GPS location and pre-configured alert messages to emergency contacts when activated.",
        "full_text": (
            "A wearable emergency alert device is disclosed. The device includes a cellular transceiver that can send SMS "
            "messages and make calls to pre-programmed emergency contacts. A GPS receiver provides location data. The device "
            "is activated either by a manual button press or automatically when an internal impact sensor detects a sudden "
            "deceleration event. The device is worn on the wrist or clipped to clothing. The battery provides 72 hours of "
            "standby time."
        ),
        "inventor": "Davis",
        "filing_year": 2019,
        "disclosed_elements": {"INV-003": ["E4"]},
        "bri_extension": {},
    },
    "US-1011": {
        "title": "Cellulose-Based Biodegradable Packaging Material",
        "type": "patent",
        "abstract": "A biodegradable packaging material made from cellulose fibers reinforced with PLA mesh, providing structural strength while being fully compostable.",
        "full_text": (
            "A biodegradable packaging material is disclosed. The material comprises a cellulose fiber base layer formed "
            "from plant pulp, reinforced with a polylactic acid (PLA) mesh that provides tensile strength. The material "
            "is formed by pressing the cellulose-PLA composite into sheets of desired thickness. The material degrades in "
            "industrial composting facilities within 120 days. The resulting packaging is suitable for dry goods but has "
            "limited moisture barrier properties."
        ),
        "inventor": "Garcia",
        "filing_year": 2020,
        "disclosed_elements": {"INV-004": ["E1", "E4"]},
        "bri_extension": {},
    },
    "US-1012": {
        "title": "Chitosan Food Preservative Coating",
        "type": "patent",
        "abstract": "An edible coating for food products made from chitosan derived from crustacean shells, providing antimicrobial protection and extending shelf life.",
        "full_text": (
            "An edible antimicrobial coating for food products is disclosed. The coating is made from chitosan, a "
            "biopolymer derived from chitin in crustacean shells. The chitosan is dissolved in an acetic acid solution "
            "and applied to food surfaces by spraying or dipping. The coating forms a thin film that inhibits the growth "
            "of common foodborne bacteria including E. coli, Salmonella, and Listeria. The coating is flavorless and "
            "odorless when applied in thin layers. Shelf life of coated produce is extended by 3-5 days at refrigerated "
            "temperatures."
        ),
        "inventor": "Tanaka",
        "filing_year": 2018,
        "disclosed_elements": {"INV-004": ["E2"]},
        "bri_extension": {},
    },
    "US-1013": {
        "title": "Beeswax Emulsion for Moisture Barrier Films",
        "type": "patent",
        "abstract": "A beeswax-based emulsion that can be applied as a coating to form a moisture barrier layer on biodegradable packaging materials.",
        "full_text": (
            "A beeswax emulsion for forming moisture barrier coatings is disclosed. The emulsion is prepared by dispersing "
            "beeswax in water with a surfactant, then applying it to packaging surfaces by spraying or brushing. The coating "
            "dries to form a continuous hydrophobic layer that significantly reduces water vapor transmission. The coating "
            "is biodegradable and food-safe. The moisture barrier performance is suitable for short-to-medium term storage "
            "of low-to-intermediate moisture foods."
        ),
        "inventor": "Mueller",
        "filing_year": 2019,
        "disclosed_elements": {"INV-004": ["E3"]},
        "bri_extension": {},
    },
    "US-1014": {
        "title": "Rosemary Oil as Natural Food Preservative",
        "type": "publication",
        "abstract": "A study on the antioxidant properties of rosemary essential oil and its effectiveness as a natural food preservative to prevent lipid oxidation.",
        "full_text": (
            "This study investigates the antioxidant properties of rosemary (Rosmarinus officinalis) essential oil and its "
            "application as a natural food preservative. Rosemary oil contains carnosic acid and rosmarinic acid, which "
            "scavenge free radicals and prevent lipid oxidation in food products. The study demonstrates that direct "
            "application of rosemary oil to food surfaces reduces oxidative spoilage by up to 60% over 30 days of storage. "
            "The oil is applied by spraying a dilute solution onto the food surface. No timed-release mechanism is "
            "described. The oil is most effective when freshly applied."
        ),
        "inventor": "Okafor",
        "filing_year": 2020,
        "disclosed_elements": {"INV-004": ["E5"]},
        "bri_extension": {},
    },
    "US-1015": {
        "title": "Secure Medication Cartridge System",
        "type": "patent",
        "abstract": "A secure cartridge-based medication dispensing system with tamper-evident seals and locking mechanisms to prevent unauthorized access to controlled substances.",
        "full_text": (
            "A secure medication cartridge system is disclosed. The system includes a cartridge receptacle that accepts "
            "pre-filled medication cartridges. Each cartridge includes a tamper-evident seal that shows visible evidence "
            "of any attempt to open it. The receptacle includes a locking mechanism that secures the cartridge in place "
            "once inserted. The system is designed for use in hospitals and clinics where controlled substances must be "
            "securely stored and tracked. The tamper-evident seal uses a frangible membrane that breaks upon first opening."
        ),
        "inventor": "Patel",
        "filing_year": 2022,
        "disclosed_elements": {"INV-005": ["E1", "E5"]},
        "bri_extension": {},
    },
    "US-1016": {
        "title": "Programmable Pill Dispenser with Timer",
        "type": "patent",
        "abstract": "A programmable pill dispenser that releases medication doses at preset times, with audible and visual reminders for the patient.",
        "full_text": (
            "A programmable pill dispenser is disclosed. The dispenser includes multiple compartments that are loaded with "
            "medication doses by a pharmacist or caregiver. A programmable timer releases each compartment at a preset time, "
            "dispensing the medication into a retrieval tray. The device sounds an audible alarm and flashes an LED when "
            "a dose is ready. If a dose is not retrieved within 30 minutes, the device logs a missed dose event. The "
            "dispenser is powered by batteries and includes a low-battery warning."
        ),
        "inventor": "Thompson",
        "filing_year": 2019,
        "disclosed_elements": {"INV-005": ["E2"]},
        "bri_extension": {},
    },
    "US-1017": {
        "title": "Biometric Patient Identification System",
        "type": "patent",
        "abstract": "A biometric identification system for patient verification in healthcare settings, using fingerprint and vein pattern recognition to ensure accurate patient identification.",
        "full_text": (
            "A biometric patient identification system is disclosed. The system uses a fingerprint scanner and an optional "
            "vein pattern reader to positively identify patients before administering medication or performing procedures. "
            "The biometric data is compared against a stored template to verify identity. The system achieves a false "
            "acceptance rate of less than 0.001% and a false rejection rate of less than 1%. The system is designed for "
            "integration with electronic health records and medication administration systems."
        ),
        "inventor": "Nakamura",
        "filing_year": 2020,
        "disclosed_elements": {"INV-005": ["E3"]},
        "bri_extension": {},
    },
    "US-1018": {
        "title": "Cellular-Connected Remote Health Monitor",
        "type": "patent",
        "abstract": "A remote patient monitoring device with cellular connectivity that transmits vital signs and device status data to a central monitoring station.",
        "full_text": (
            "A remote health monitoring device with cellular connectivity is disclosed. The device measures patient vital "
            "signs including heart rate, blood pressure, and oxygen saturation. A cellular transceiver (4G LTE) transmits "
            "the measured data to a central monitoring station at configurable intervals. The device includes a backup "
            "battery that provides 24 hours of operation during power outages. The cellular connection ensures that patient "
            "data is transmitted regardless of local WiFi availability."
        ),
        "inventor": "Rossi",
        "filing_year": 2021,
        "disclosed_elements": {"INV-005": ["E4"]},
        "bri_extension": {},
    },
    "US-1019": {
        "title": "Hydrophobic Silica Nanoparticle Coating",
        "type": "patent",
        "abstract": "A hydrophobic coating formulation using silica nanoparticles that creates a superhydrophobic surface with water contact angles exceeding 150 degrees.",
        "full_text": (
            "A hydrophobic coating formulation is disclosed. The coating comprises silica nanoparticles dispersed in a "
            "solvent carrier, along with a hydrophobic silane coupling agent. When applied to a surface and cured, the "
            "coating forms a hierarchical micro-nano structure that traps air and causes water droplets to bead with "
            "contact angles exceeding 150 degrees (superhydrophobic). The coating is transparent and can be applied to "
            "glass, metal, and plastic substrates. The coating maintains its hydrophobicity for up to 12 months under "
            "outdoor exposure."
        ),
        "inventor": "Andersson",
        "filing_year": 2020,
        "disclosed_elements": {"INV-006": ["E1"]},
        "bri_extension": {},
    },
    "US-1020": {
        "title": "TiO2 Photocatalytic Self-Cleaning Glass",
        "type": "patent",
        "abstract": "A photocatalytic self-cleaning glass coating using titanium dioxide nanoparticles that break down organic contaminants when exposed to ultraviolet light.",
        "full_text": (
            "A photocatalytic self-cleaning coating for glass is disclosed. The coating comprises a layer of titanium dioxide "
            "(TiO2) nanoparticles that, when exposed to ultraviolet light, generate reactive oxygen species that decompose "
            "organic contaminants on the surface. The photocatalytic reaction also makes the surface hydrophilic, causing "
            "water to sheet evenly and wash away decomposed debris. The coating is applied by spray pyrolysis and forms a "
            "transparent, durable layer. The self-cleaning effect is maintained as long as the coating is exposed to "
            "sufficient UV light."
        ),
        "inventor": "Liu",
        "filing_year": 2019,
        "disclosed_elements": {"INV-006": ["E2", "E3"]},
        "bri_extension": {},
    },
}

EXAMINER_POOL = {
    "EXAM-01": {
        "name": "Dr. Patel",
        "strictness": 0.3,
        "argument_sensitivity": 0.8,
        "allowance_rate_bucket": "high",
        "preferred_art_unit": "G05B",
    },
    "EXAM-02": {
        "name": "Dr. Kowalski",
        "strictness": 0.7,
        "argument_sensitivity": 0.2,
        "allowance_rate_bucket": "low",
        "preferred_art_unit": "A01G",
    },
    "EXAM-03": {
        "name": "Dr. Chen",
        "strictness": 0.5,
        "argument_sensitivity": 0.5,
        "allowance_rate_bucket": "medium",
        "preferred_art_unit": "B64D",
    },
}

# Teaching-away relationships: ref_id -> set of ref_ids it teaches away from combining with
TEACHING_AWAY: Dict[str, List[str]] = {
    "US-1002": ["US-1003"],  # US-1002 says soil moisture sensors are unreliable
    "US-1008": ["US-1007", "US-1009"],  # US-1008 says gyroscopes are unsuitable for fall detection
}

# Unexpected-results element combinations per invention
# Each entry: invention_id -> list of element_id sets that produce unexpected results
UNEXPECTED_RESULTS: Dict[str, List[List[str]]] = {
    "INV-004": [["E2", "E3", "E5"]],  # chitosan+beeswax+rosemary oil synergistic
}

# ---------------------------------------------------------------------------
# 2. Pydantic v2 Models
# ---------------------------------------------------------------------------

class ClaimElement(BaseModel):
    """A building block for assembling claim language."""
    element_id: str = Field(..., description="Unique identifier for the element (e.g., 'E1')")
    description: str = Field(..., description="Text description of the element")
    is_essential: bool = Field(default=False, description="Whether this element is essential to the invention")
    prior_art_coverage: List[str] = Field(default=[], description="List of ref_ids that partially disclose this element")


class Invention(BaseModel):
    """An invention from the pool — reference data used by examiner logic."""
    invention_id: str = Field(..., description="Unique identifier")
    title: str = Field(..., description="Title of the invention")
    specification: str = Field(..., description="Full written description (returned to agent)")
    claim_elements: List[ClaimElement] = Field(..., description="Building blocks for assembling claims")
    inventive_concept: str = Field(..., description="Hidden — the patentable insight, never exposed")
    prior_art_overlaps: Dict[str, List[str]] = Field(default={}, description="Hidden — element_id -> list of ref_ids")


class PriorArtReference(BaseModel):
    """A prior art patent or publication in the searchable database."""
    ref_id: str = Field(..., description="Unique identifier (e.g., 'US-1001')")
    title: str = Field(..., description="Title of the patent or publication")
    type: str = Field(..., description="Either 'patent' or 'publication'")
    abstract: str = Field(..., description="Brief description")
    disclosed_elements: Dict[str, List[str]] = Field(default={}, description="Hidden — invention_id -> list of element_ids disclosed")
    bri_extension: Dict[str, List[str]] = Field(default={}, description="Hidden — invention_id -> additional element_ids under BRI")
    full_text: str = Field(..., description="Full text returned by read_prior_art")
    inventor: Optional[str] = Field(None, description="Inventor name (if patent)")
    filing_year: int = Field(..., description="Year of filing or publication")


class Examiner(BaseModel):
    """A patent examiner — hidden entity, never exposed directly to the agent."""
    examiner_id: str = Field(..., description="Unique identifier")
    name: str = Field(..., description="Display name visible in office actions and status")
    strictness: float = Field(default=0.5, ge=0.0, le=1.0, description="How likely to maintain rejections (0=lenient, 1=strict)")
    argument_sensitivity: float = Field(default=0.5, ge=0.0, le=1.0, description="How responsive to legal arguments (high=arguments work well)")
    allowance_rate_bucket: str = Field(default="medium", description="One of 'low', 'medium', 'high'")
    preferred_art_unit: str = Field(default="", description="CPC classification area")


class PatentApplication(BaseModel):
    """A filed patent application under prosecution."""
    app_id: str = Field(..., description="Unique identifier (e.g., 'APP-001')")
    invention_id: str = Field(..., description="Identifies which invention is used")
    title: str = Field(..., description="Title of the invention")
    status: str = Field(default="filed", description="Current prosecution stage")
    filing_day: int = Field(default=0, description="Current day of prosecution")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls")
    call_limit: int = Field(default=200, ge=1, description="Maximum tool calls before abandonment")
    examiner_id: Optional[str] = Field(None, description="Assigned examiner (set when first OA is issued)")
    oa_count: int = Field(default=0, ge=0, description="Number of Office Actions received")
    is_active: bool = Field(default=True, description="False when allowed or abandoned")
    win_condition: str = Field(default="allow_all", description="Requirement for success")


class Claim(BaseModel):
    """A single patent claim within an application."""
    claim_id: str = Field(..., description="Unique identifier (e.g., 'APP-001-cl-1')")
    app_id: str = Field(..., description="Foreign key to PatentApplication")
    text: str = Field(..., description="Assembled claim language")
    status: str = Field(default="pending", description="One of: pending, rejected_102, rejected_103, rejected_112, objected, allowed, canceled")
    is_independent: bool = Field(default=True, description="Whether this is an independent claim")
    parent_claim_id: Optional[str] = Field(None, description="For dependent claims, the claim they depend from")
    rejection_reasoning: Optional[str] = Field(None, description="Examiner's reasoning for any rejection")
    elements: List[str] = Field(default=[], description="Element_ids used to build this claim")


class Rejection(BaseModel):
    """A single rejection within an Office Action."""
    claim_id: str = Field(..., description="Claim ID being rejected")
    statute: str = Field(..., pattern="^(102|103|112)$", description="Statute: '102', '103', or '112'")
    reasoning: str = Field(..., description="Examiner's reasoning")
    cited_references: List[str] = Field(default=[], description="Prior art ref_ids cited")


class OfficeAction(BaseModel):
    """An Office Action issued by the examiner."""
    oa_id: str = Field(..., description="Unique identifier (e.g., 'OA-001')")
    app_id: str = Field(..., description="Foreign key to PatentApplication")
    action_type: str = Field(..., description="One of: non_final, final, advisory, notice_of_allowance")
    issue_day: int = Field(..., description="Day when issued")
    rejections: List[Rejection] = Field(default=[], description="List of rejections")
    examiner_notes: Optional[str] = Field(None, description="Hints or suggestions")
    is_response_to: Optional[str] = Field(None, description="oa_id this responds to (null for first OA)")


# TeachingAwayEntry and UnexpectedResultEntry for state tracking
class TeachingAwayEntry(BaseModel):
    """Tracks a teaching-away relationship (hidden)."""
    ref_id: str = Field(..., description="Reference that teaches away")
    away_from: List[str] = Field(default=[], description="Reference IDs it teaches away from combining with")


class UnexpectedResultEntry(BaseModel):
    """Tracks unexpected-results combinations (hidden)."""
    invention_id: str = Field(..., description="Invention ID")
    combinations: List[List[str]] = Field(default=[], description="Element combinations that produce unexpected results")


class PendingAmendment(BaseModel):
    """A pending claim amendment awaiting next OA."""
    claim_id: str = Field(..., description="Target claim ID or 'new'")
    action: str = Field(..., pattern="^(cancel|replace|add)$")
    elements: List[str] = Field(default=[], description="Element_ids for replace/add")
    is_independent: bool = Field(default=True)
    depends_on: Optional[int] = Field(None, description="Claim index to depend from (0-based)")


class PendingArgument(BaseModel):
    """A pending legal argument awaiting next OA."""
    argument_text: str = Field(..., description="The argument text")
    target_claim_ids: Optional[List[str]] = Field(None, description="Which claims it addresses (null = all)")


class PendingInterview(BaseModel):
    """A scheduled interview awaiting next advance_time."""
    topics: Optional[List[str]] = Field(None, description="Topics to discuss")
    scheduled_day: int = Field(..., description="Day when the interview is scheduled")


class ClaimCraftState(BaseModel):
    """Top-level state model holding the full prosecution environment."""
    # Active applications
    applications: Dict[str, PatentApplication] = Field(default={}, description="Applications by app_id")
    claims: Dict[str, Claim] = Field(default={}, description="All claims by claim_id")
    office_actions: Dict[str, OfficeAction] = Field(default={}, description="All office actions by oa_id")
    
    # Reference data (immutable)
    inventions: Dict[str, Invention] = Field(default={}, description="Invention pool")
    prior_art: Dict[str, PriorArtReference] = Field(default={}, description="Prior art database")
    examiners: Dict[str, Examiner] = Field(default={}, description="Examiner pool")
    
    # Hidden mechanic data
    teaching_away: Dict[str, List[str]] = Field(default={}, description="Hidden: teaching-away relationships")
    unexpected_results: Dict[str, List[List[str]]] = Field(default={}, description="Hidden: unexpected-results combos")
    
    # Counters and tracking
    next_app_num: int = Field(default=1, ge=1, description="Counter for app_id generation")
    next_claim_nums: Dict[str, int] = Field(default={}, description="Counter for claim_id per app")
    next_oa_nums: Dict[str, int] = Field(default={}, description="Counter for oa_id per app")
    
    # Pending responses (cleared after next OA is generated)
    pending_amendments: Dict[str, List[PendingAmendment]] = Field(default={}, description="Pending amendments per app")
    pending_arguments: Dict[str, Optional[PendingArgument]] = Field(default={}, description="Pending argument per app")
    pending_interviews: Dict[str, PendingInterview] = Field(default={}, description="Pending interviews per app")
    
    # OA generation timing tracking
    last_oa_days: Dict[str, int] = Field(default={}, description="Day when last OA was issued per app")
    first_exam_pending: Dict[str, bool] = Field(default={}, description="Whether first exam OA is pending generation")
    
    # Track whether an OA is awaiting response
    awaiting_response: Dict[str, bool] = Field(default={}, description="True when an OA is pending response")
    
    # Track whether interview was held
    interview_held: Dict[str, bool] = Field(default={}, description="Whether interview was held for this app")
    
    # Track whether after-final state
    after_final: Dict[str, bool] = Field(default={}, description="Whether app is in after-final state")
    
    # Episode configuration
    current_app_id: Optional[str] = Field(None, description="Currently active application ID")
    episode_invention_id: str = Field(default="INV-001", description="Invention ID for this episode")


# ---------------------------------------------------------------------------
# 3. Environment Class
# ---------------------------------------------------------------------------

def _build_invention(inv_data: dict) -> Invention:
    """Build an Invention from a raw data dict, computing prior_art_overlaps."""
    elements = [ClaimElement(**e) for e in inv_data["claim_elements"]]
    overlaps: Dict[str, List[str]] = {}
    for e in elements:
        overlaps[e.element_id] = list(e.prior_art_coverage)
    return Invention(
        invention_id=inv_data["invention_id"] if "invention_id" in inv_data else "",
        title=inv_data["title"],
        specification=inv_data["specification"],
        claim_elements=elements,
        inventive_concept=inv_data["inventive_concept"],
        prior_art_overlaps=overlaps,
    )


def _init_reference_data() -> Tuple[Dict[str, Invention], Dict[str, PriorArtReference], Dict[str, Examiner]]:
    """Initialize reference data from constant pools."""
    inventions: Dict[str, Invention] = {}
    for inv_id, data in INVENTION_POOL.items():
        inv_data = dict(data)
        inv_data["invention_id"] = inv_id
        inventions[inv_id] = _build_invention(inv_data)
    
    prior_art: Dict[str, PriorArtReference] = {}
    for ref_id, data in PRIOR_ART_POOL.items():
        prior_art[ref_id] = PriorArtReference(ref_id=ref_id, **data)
    
    examiners: Dict[str, Examiner] = {}
    for ex_id, data in EXAMINER_POOL.items():
        examiners[ex_id] = Examiner(examiner_id=ex_id, **data)
    
    return inventions, prior_art, examiners


# Pre-initialize reference data
_INVENTIONS, _PRIOR_ART, _EXAMINERS = _init_reference_data()


def _get_examiner_for_invention(invention_id: str) -> str:
    """Deterministically assign an examiner based on invention_id."""
    idx = (int(invention_id.split("-")[1]) - 1) % 3
    return ["EXAM-01", "EXAM-02", "EXAM-03"][idx]


def _element_ids_text(elements: List[str], invention: Invention) -> str:
    """Build claim text from element_ids by looking up descriptions."""
    elem_map = {e.element_id: e.description for e in invention.claim_elements}
    parts = [elem_map.get(eid, eid) for eid in elements if eid in elem_map]
    return "; ".join(parts) if parts else ""


def _count_elements_disclosed(ref: PriorArtReference, invention_id: str, elements: List[str]) -> List[str]:
    """Return which of the given elements are disclosed by the reference (including BRI extensions)."""
    disclosed = set(ref.disclosed_elements.get(invention_id, []))
    bri = set(ref.bri_extension.get(invention_id, []))
    covered = disclosed | bri
    return [e for e in elements if e in covered]


def _reference_covers_all(ref: PriorArtReference, invention_id: str, elements: List[str]) -> bool:
    """Check if a single reference (with BRI) covers all given elements."""
    covered = _count_elements_disclosed(ref, invention_id, elements)
    return len(covered) == len(elements)


def _bri_reasoning(ref: PriorArtReference, invention_id: str, elements: List[str]) -> List[str]:
    """Generate BRI reasoning for elements covered by extension rather than direct disclosure."""
    disclosed = set(ref.disclosed_elements.get(invention_id, []))
    bri = set(ref.bri_extension.get(invention_id, []))
    reasons = []
    for e in elements:
        if e in bri and e not in disclosed:
            reasons.append(e)
    return reasons


def _check_teaching_away(cited_refs: List[str], teaching_away: Dict[str, List[str]]) -> bool:
    """Check if any cited reference teaches away from combining with another cited reference."""
    for ref in cited_refs:
        if ref in teaching_away:
            away_from = set(teaching_away[ref])
            if any(other in away_from for other in cited_refs if other != ref):
                return True
    return False


def _check_unexpected_results(invention_id: str, elements: List[str],
                               unexpected_results: Dict[str, List[List[str]]]) -> bool:
    """Check if the combination of elements produces unexpected results."""
    if invention_id not in unexpected_results:
        return False
    elem_set = set(elements)
    for combo in unexpected_results[invention_id]:
        if set(combo).issubset(elem_set):
            return True
    return False


class ClaimCraft:
    """Patent prosecution simulation environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config.
        
        The config dict may include:
            - episode_invention_id: str  (default "INV-001")
            - Any other ClaimCraftState fields to override defaults.
        """
        ref_inventions, ref_prior_art, ref_examiners = _init_reference_data()
        
        episode_invention_id = config.get("episode_invention_id", "INV-001")
        if episode_invention_id not in INVENTION_POOL:
            episode_invention_id = "INV-001"
        
        default_config = {
            "inventions": {k: v.model_dump() for k, v in ref_inventions.items()},
            "prior_art": {k: v.model_dump() for k, v in ref_prior_art.items()},
            "examiners": {k: v.model_dump() for k, v in ref_examiners.items()},
            "teaching_away": dict(TEACHING_AWAY),
            "unexpected_results": dict(UNEXPECTED_RESULTS),
            "episode_invention_id": episode_invention_id,
        }
        
        merged = {**default_config, **config}
        merged["episode_invention_id"] = episode_invention_id  # ensure it's set correctly
        self.config = ClaimCraftState(**merged)

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _get_invention(self, invention_id: str) -> Invention:
        return self.config.inventions[invention_id]

    def _get_prior_art(self, ref_id: str) -> PriorArtReference:
        return self.config.prior_art[ref_id]

    def _get_examiner(self, examiner_id: str) -> Examiner:
        return self.config.examiners[examiner_id]

    def _get_app(self, app_id: str) -> PatentApplication:
        return self.config.applications[app_id]

    def _next_app_id(self) -> str:
        n = self.config.next_app_num
        self.config.next_app_num += 1
        return f"APP-{n:03d}"

    def _next_claim_id(self, app_id: str) -> str:
        n = self.config.next_claim_nums.get(app_id, 1)
        self.config.next_claim_nums[app_id] = n + 1
        return f"{app_id}-cl-{n}"

    def _next_oa_id(self, app_id: str) -> str:
        n = self.config.next_oa_nums.get(app_id, 1)
        self.config.next_oa_nums[app_id] = n + 1
        return f"OA-{n:03d}"

    def _increment_calls(self, app_id: str):
        """Increment the call counter for the given application."""
        if app_id in self.config.applications:
            app = self.config.applications[app_id]
            app.total_calls += 1
            if app.total_calls >= app.call_limit:
                app.is_active = False
                app.status = "abandoned"

    def _get_pending_claims_for_app(self, app_id: str) -> List[Claim]:
        """Get all non-canceled claims for an application, sorted by claim_id."""
        return sorted(
            [c for c in self.config.claims.values() if c.app_id == app_id and c.status != "canceled"],
            key=lambda c: c.claim_id,
        )

    def _get_active_claims_for_app(self, app_id: str) -> List[Claim]:
        """Get all pending/allowed claims for an application."""
        return [c for c in self.config.claims.values() if c.app_id == app_id and c.status not in ("canceled",)]

    def _get_oa_for_app(self, app_id: str, index: int = -1) -> Optional[OfficeAction]:
        """Get the most recent (or nth) OA for an application."""
        app_actions = sorted(
            [oa for oa in self.config.office_actions.values() if oa.app_id == app_id],
            key=lambda oa: oa.issue_day,
        )
        if not app_actions:
            return None
        if index == -1:
            return app_actions[-1]
        if 0 <= index < len(app_actions):
            return app_actions[index]
        return None

    def _validate_app_active(self, app_id: str) -> Optional[str]:
        """Validate app exists and is active. Returns error message or None."""
        if app_id not in self.config.applications:
            return f"Application {app_id} not found."
        app = self.config.applications[app_id]
        if not app.is_active:
            return f"Application {app_id} is {app.status} and no longer active."
        return None

    def _generate_oa_for_app(self, app_id: str, current_day: int) -> OfficeAction:
        """Generate a new Office Action for the application, considering pending responses.
        
        NOTE: All state mutations happen AFTER all computations are completed,
        to ensure atomicity (defect #3 fix).
        """
        app = self.config.applications[app_id]
        invention = self._get_invention(app.invention_id)
        examiner = self._get_examiner(app.examiner_id)
        
        # Determine the previous OA (if any)
        prev_oa = self._get_oa_for_app(app_id)
        
        # Determine OA number
        oa_number = app.oa_count + 1
        
        # Determine if this should be a final rejection
        is_final = False
        if oa_number >= 2 and prev_oa:
            non_final_count = sum(1 for oa in self.config.office_actions.values()
                                  if oa.app_id == app_id and oa.action_type == "non_final")
            if non_final_count >= 1:
                all_resolved = self._check_if_all_rejections_resolved(app_id)
                if not all_resolved:
                    if examiner.strictness >= 0.6:
                        is_final = True
                    elif non_final_count >= 2:
                        is_final = True
                    elif non_final_count >= 1 and examiner.strictness >= 0.4:
                        is_final = (oa_number % 2 == 0)
        
        # Compute examiner_notes FIRST (before any state mutations, pure read-only)
        examiner_notes = self._generate_notes(app, examiner, is_final)
        
        # Process pending amendments (state mutation — do after notes computation)
        pending_amends = self.config.pending_amendments.get(app_id, [])
        if pending_amends:
            self._apply_amendments(app_id, pending_amends, is_final)
            self.config.pending_amendments.pop(app_id, None)
        
        # Process pending argument (state mutation)
        pending_arg = self.config.pending_arguments.get(app_id, None)
        arg_effectiveness = 0.0
        if pending_arg is not None:
            arg_effectiveness = self._evaluate_argument(app_id, pending_arg)
            self.config.pending_arguments.pop(app_id, None)
        
        # Process pending interview (state mutation)
        interview_effectiveness = 0.0
        if self.config.pending_interviews.get(app_id) is not None:
            interview_effectiveness = 0.3
            self.config.interview_held[app_id] = True
            self.config.pending_interviews.pop(app_id, None)
        
        # Determine which claims to examine
        all_claims = self._get_active_claims_for_app(app_id)
        pending_claims = [c for c in all_claims if c.status == "pending"]
        already_rejected = [c for c in all_claims if c.status.startswith("rejected_")]
        
        # Generate rejections
        new_rejections: List[Rejection] = []
        withdrawn_claim_ids: List[str] = []
        
        for claim in already_rejected:
            withdraw = self._should_withdraw_rejection(claim, prev_oa, arg_effectiveness,
                                                        interview_effectiveness, examiner, invention)
            if withdraw:
                claim.status = "pending"
                claim.rejection_reasoning = None
                withdrawn_claim_ids.append(claim.claim_id)
        
        for claim in pending_claims:
            rejection = self._examine_claim(claim, invention, arg_effectiveness,
                                             interview_effectiveness, examiner)
            if rejection:
                new_rejections.append(rejection)
                claim.status = f"rejected_{rejection.statute}"
                claim.rejection_reasoning = rejection.reasoning
        
        # Build the OA
        if is_final and not new_rejections and not already_rejected:
            action_type = "notice_of_allowance"
            rejections_list = []
            app.status = "allowed"
        elif not new_rejections and not already_rejected:
            action_type = "notice_of_allowance"
            rejections_list = []
            app.status = "allowed"
        elif is_final:
            action_type = "final"
            all_rej = list(new_rejections)
            for claim in already_rejected:
                if claim.claim_id not in withdrawn_claim_ids and claim.rejection_reasoning:
                    if prev_oa:
                        for r in prev_oa.rejections:
                            if r.claim_id == claim.claim_id:
                                all_rej.append(r)
                                break
                    else:
                        all_rej.append(Rejection(
                            claim_id=claim.claim_id,
                            statute=claim.status.split("_")[1] if "_" in claim.status else "103",
                            reasoning=claim.rejection_reasoning,
                            cited_references=[],
                        ))
            rejections_list = all_rej
            app.status = "final_rejected"
        else:
            action_type = "non_final"
            all_rej = list(new_rejections)
            for claim in already_rejected:
                if claim.claim_id not in withdrawn_claim_ids and claim.rejection_reasoning:
                    if prev_oa:
                        for r in prev_oa.rejections:
                            if r.claim_id == claim.claim_id:
                                all_rej.append(r)
                                break
            rejections_list = all_rej
            app.status = "oa_issued"
        
        # Update claim statuses based on rejections
        for r in rejections_list:
            claim_obj = self.config.claims.get(r.claim_id)
            if claim_obj and claim_obj.status not in ("allowed", "canceled"):
                claim_obj.status = f"rejected_{r.statute}"
                claim_obj.rejection_reasoning = r.reasoning
        
        # If no rejections and not already allowed, allow all claims
        if not rejections_list and app.status != "allowed":
            for claim in self._get_active_claims_for_app(app_id):
                claim.status = "allowed"
                claim.rejection_reasoning = None
            app.status = "allowed"
            action_type = "notice_of_allowance"
        
        oa_id = self._next_oa_id(app_id)
        oa = OfficeAction(
            oa_id=oa_id,
            app_id=app_id,
            action_type=action_type,
            issue_day=current_day,
            rejections=rejections_list,
            examiner_notes=examiner_notes,
            is_response_to=prev_oa.oa_id if prev_oa else None,
        )
        
        # Update state
        app.oa_count = oa_number
        app.filing_day = current_day
        self.config.office_actions[oa_id] = oa
        self.config.last_oa_days[app_id] = current_day
        self.config.awaiting_response[app_id] = True
        
        return oa

    def _examine_claim(self, claim: Claim, invention: Invention,
                        arg_effectiveness: float, interview_effectiveness: float,
                        examiner: Examiner) -> Optional[Rejection]:
        """Examine a single claim against prior art and generate a rejection if appropriate."""
        elements = claim.elements
        
        all_refs = list(self.config.prior_art.values())
        invention_id = invention.invention_id
        
        # Step 1: Check if any single reference (with BRI) covers all elements -> §102
        for ref in all_refs:
            if _reference_covers_all(ref, invention_id, elements):
                bri_elements = _bri_reasoning(ref, invention_id, elements)
                bri_note = ""
                if bri_elements:
                    elem_descs = []
                    elem_map = {e.element_id: e.description for e in invention.claim_elements}
                    for e in bri_elements:
                        elem_descs.append(f"'{elem_map.get(e, e)}'")
                    bri_note = (
                        f" Under the broadest reasonable interpretation, the claim term(s) "
                        f"{' and '.join(elem_descs)} read on structures disclosed in {ref.ref_id}."
                    )
                reasoning = (
                    f"Claim {claim.claim_id} is rejected under 35 U.S.C. §102 as anticipated by "
                    f"{ref.ref_id} ({ref.title}). {ref.ref_id} discloses every element of the claim."
                    f"{bri_note}"
                )
                return Rejection(
                    claim_id=claim.claim_id,
                    statute="102",
                    reasoning=reasoning,
                    cited_references=[ref.ref_id],
                )
        
        # Step 2: Check if a combination of 2-3 references covers all elements -> §103
        best_combination = None
        for i, ref1 in enumerate(all_refs):
            covered1 = set(_count_elements_disclosed(ref1, invention_id, elements))
            for j, ref2 in enumerate(all_refs):
                if i == j:
                    continue
                covered2 = set(_count_elements_disclosed(ref2, invention_id, elements))
                combined = covered1 | covered2
                if len(combined) == len(elements):
                    best_combination = [ref1.ref_id, ref2.ref_id]
                    if _check_teaching_away(best_combination, self.config.teaching_away):
                        pass
                    break
            if best_combination:
                break
        
        if best_combination is None:
            for i, ref1 in enumerate(all_refs):
                covered1 = set(_count_elements_disclosed(ref1, invention_id, elements))
                for j, ref2 in enumerate(all_refs):
                    if i == j:
                        continue
                    covered2 = set(_count_elements_disclosed(ref2, invention_id, elements))
                    for k, ref3 in enumerate(all_refs):
                        if k in (i, j):
                            continue
                        covered3 = set(_count_elements_disclosed(ref3, invention_id, elements))
                        combined = covered1 | covered2 | covered3
                        if len(combined) == len(elements):
                            best_combination = [ref1.ref_id, ref2.ref_id, ref3.ref_id]
                            break
                    if best_combination:
                        break
                if best_combination:
                    break
        
        if best_combination:
            coverage_details = []
            for r in best_combination:
                ref_obj = self.config.prior_art[r]
                cov = _count_elements_disclosed(ref_obj, invention_id, elements)
                elem_map = {e.element_id: e.description for e in invention.claim_elements}
                cov_descs = [elem_map.get(e, e) for e in cov]
                coverage_details.append(f"{r} discloses: {', '.join(cov_descs)}")
            
            unexpected = _check_unexpected_results(invention_id, elements, self.config.unexpected_results)
            teaches_away = _check_teaching_away(best_combination, self.config.teaching_away)
            
            reasoning = (
                f"Claim {claim.claim_id} is rejected under 35 U.S.C. §103 as obvious over "
                f"{' and '.join(best_combination)}. "
                f"{' '.join(coverage_details)}. "
                f"It would have been obvious to a person having ordinary skill in the art (PHOSITA) to combine "
                f"these references because they are in the same field of endeavor and their teachings are "
                f"complementary."
            )
            if teaches_away:
                reasoning += (
                    f" Note: The combination may be rebutted if there is evidence that one reference "
                    f"teaches away from the others."
                )
            
            return Rejection(
                claim_id=claim.claim_id,
                statute="103",
                reasoning=reasoning,
                cited_references=list(best_combination),
            )
        
        # Step 3: Check for §112 (indefiniteness) — detect overly broad functional language
        # that lacks structural support in the specification
        specification = invention.specification.lower()
        for eid in elements:
            elem_map = {e.element_id: e.description for e in invention.claim_elements}
            desc = elem_map.get(eid, "").lower()
            # Detect functional language like "module", "mechanism", "controller", "unit"
            # that is described broadly without specific structural support
            functional_keywords = ["module", "mechanism", "controller", "unit", "system", "assembly"]
            is_functional = any(kw in desc for kw in functional_keywords)
            if is_functional:
                # Check if the specification provides specific structural support
                # by looking for the specific structure after the functional name
                desc_words = desc.split()
                has_structure = False
                for word in desc_words:
                    if len(word) > 3 and word not in functional_keywords and word in specification:
                        has_structure = True
                        break
                if not has_structure:
                    # The specification may still provide support through context
                    # Only reject if the term is purely functional with no structural anchor
                    pass
        
        # Only issue §112 if claim uses purely functional terms with no structural anchor
        # and the examiner is strict enough to raise definiteness issues
        functional_only = True
        for eid in elements:
            elem_map = {e.element_id: e.description for e in invention.claim_elements}
            desc = elem_map.get(eid, "").lower()
            structural_terms = ["sensor", "actuator", "layer", "transceiver", "coating",
                               "array", "mesh", "valve", "probe", "gear", "cartridge", "seal",
                               "dispenser", "timer", "identifier", "altimeter", "foam", "fiber",
                               "arm", "strut", "spring", "chamber", "pump", "filter"]
            if any(st in desc for st in structural_terms):
                functional_only = False
                break
        
        if functional_only and len(elements) >= 3 and examiner.strictness >= 0.5:
            reasoning = (
                f"Claim {claim.claim_id} is rejected under 35 U.S.C. §112(b) as indefinite. "
                f"The claim elements are expressed in purely functional language without sufficient "
                f"structural support in the specification. One or more claim terms fail to inform "
                f"those skilled in the art about the scope of the invention with reasonable certainty."
            )
            return Rejection(
                claim_id=claim.claim_id,
                statute="112",
                reasoning=reasoning,
                cited_references=[],
            )
        
        return None

    def _should_withdraw_rejection(self, claim: Claim, prev_oa: Optional[OfficeAction],
                                    arg_effectiveness: float, interview_effectiveness: float,
                                    examiner: Examiner, invention: Invention) -> bool:
        """Determine if a rejection should be withdrawn based on the agent's response."""
        if claim.status not in ("rejected_102", "rejected_103", "rejected_112", "objected"):
            return False
        
        rejection = None
        if prev_oa:
            for r in prev_oa.rejections:
                if r.claim_id == claim.claim_id:
                    rejection = r
                    break
        
        if not rejection:
            return False
        
        statute = rejection.statute
        elements = claim.elements
        
        total_effectiveness = (arg_effectiveness * examiner.argument_sensitivity) + interview_effectiveness
        
        if statute == "102":
            cited_refs = rejection.cited_references
            if cited_refs:
                ref = self.config.prior_art.get(cited_refs[0])
                if ref:
                    if _reference_covers_all(ref, invention.invention_id, elements):
                        if arg_effectiveness >= 0.7 and examiner.argument_sensitivity >= 0.6:
                            return True
                        return False
                    else:
                        return True
                return True
        
        elif statute == "103":
            cited_refs = rejection.cited_references
            if cited_refs:
                disclosed_elements: set = set()
                for r_id in cited_refs:
                    ref_obj = self.config.prior_art.get(r_id)
                    if ref_obj:
                        disclosed_elements.update(
                            _count_elements_disclosed(ref_obj, invention.invention_id, elements)
                        )
                
                if not set(elements).issubset(disclosed_elements):
                    return True
                
                if _check_teaching_away(cited_refs, self.config.teaching_away):
                    if arg_effectiveness >= 0.4:
                        return True
                
                if _check_unexpected_results(invention.invention_id, elements, self.config.unexpected_results):
                    if arg_effectiveness >= 0.5:
                        return True
                
                if total_effectiveness >= 0.7:
                    return True
                
                if examiner.strictness >= 0.6 and total_effectiveness < 0.8:
                    return False
            
            return False
        
        elif statute == "112":
            if self.config.pending_amendments.get(claim.app_id):
                return True
            if total_effectiveness >= 0.5:
                return True
            return False
        
        return False

    def _check_if_all_rejections_resolved(self, app_id: str) -> bool:
        """Check if all previous rejections have been resolved by pending amendments/arguments."""
        prev_oa = self._get_oa_for_app(app_id)
        if not prev_oa:
            return True
        
        pending_amends = self.config.pending_amendments.get(app_id, [])
        if pending_amends:
            canceled_ids = set(a.claim_id for a in pending_amends if a.action == "cancel")
            for rejection in prev_oa.rejections:
                if rejection.claim_id in canceled_ids:
                    continue
                return False
            return True
        
        return False

    def _evaluate_argument(self, app_id: str, pending_arg: PendingArgument) -> float:
        """Evaluate the quality/effectiveness of a submitted argument. Returns 0.0-1.0."""
        text = pending_arg.argument_text.lower()
        score = 0.0
        
        if "teach" in text and "away" in text:
            score = max(score, 0.7)
        
        if "unexpected" in text and ("result" in text or "effect" in text or "synergistic" in text):
            score = max(score, 0.8)
        
        if "single" in text and "reference" in text:
            score = max(score, 0.6)
        
        if "broadest reasonable" in text or "bri" in text or "broad" in text:
            score = max(score, 0.5)
        
        if "phosita" in text or "ordinary skill" in text or "person having" in text:
            score = max(score, 0.5)
        
        if "structural" in text or "specific" in text:
            score = max(score, 0.4)
        
        if "commercial success" in text or "long-felt need" in text or "industry praise" in text:
            score = max(score, 0.6)
        
        if score == 0.0 and len(text) > 50:
            score = 0.3
        
        return score

    def _generate_notes(self, app: PatentApplication, examiner: Examiner, is_final: bool) -> Optional[str]:
        """Generate examiner notes for the OA.
        
        Args:
            app: The PatentApplication (provides oa_count, not OfficeAction).
            examiner: The assigned Examiner.
            is_final: Whether this OA is a final office action.
        """
        notes = []
        
        if is_final:
            notes.append("This is a FINAL Office Action. Applicant's response is limited by 37 CFR 1.116.")
        
        if examiner.allowance_rate_bucket == "low":
            if app.oa_count >= 2:
                notes.append("Applicant is reminded that claims are given their broadest reasonable interpretation.")
        
        if examiner.allowance_rate_bucket == "high":
            if app.oa_count >= 1:
                notes.append("The examiner is available for an interview to discuss allowable subject matter.")
        
        if examiner.preferred_art_unit:
            notes.append(f"Art Unit: {examiner.preferred_art_unit}")
        
        return " ".join(notes) if notes else None

    def _apply_amendments(self, app_id: str, amendments: List[PendingAmendment], is_final: bool):
        """Apply pending amendments to the claims."""
        app = self.config.applications[app_id]
        invention = self._get_invention(app.invention_id)
        all_claims = sorted(
            [c for c in self.config.claims.values() if c.app_id == app_id and c.status != "canceled"],
            key=lambda c: c.claim_id,
        )
        
        for amend in amendments:
            if amend.action == "cancel":
                claim = self.config.claims.get(amend.claim_id)
                if claim:
                    claim.status = "canceled"
            
            elif amend.action == "replace":
                claim = self.config.claims.get(amend.claim_id)
                if claim:
                    if is_final:
                        new_elements = set(amend.elements)
                        old_elements = set(claim.elements)
                        if not new_elements.issubset(old_elements):
                            continue
                    claim.elements = list(amend.elements)
                    claim.text = _element_ids_text(amend.elements, invention)
                    claim.is_independent = amend.is_independent
                    if claim.status.startswith("rejected_") or claim.status in ("objected",):
                        claim.status = "pending"
                        claim.rejection_reasoning = None
            
            elif amend.action == "add":
                if is_final:
                    continue
                
                claim_id = self._next_claim_id(app_id)
                text = _element_ids_text(amend.elements, invention)
                dependent_on = None
                if not amend.is_independent and amend.depends_on is not None:
                    if 0 <= amend.depends_on < len(all_claims):
                        dependent_on = all_claims[amend.depends_on].claim_id
                
                new_claim = Claim(
                    claim_id=claim_id,
                    app_id=app_id,
                    text=text,
                    status="pending",
                    is_independent=amend.is_independent,
                    parent_claim_id=dependent_on,
                    elements=list(amend.elements),
                )
                self.config.claims[claim_id] = new_claim

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def view_client_brief(self) -> dict:
        """Returns the invention specification (title, description, and claim element building blocks).

        No side effects. No parameters.

        Returns:
            Dictionary with invention_id, title, specification, and claim_elements list.
        """
        inv_id = self.config.episode_invention_id
        invention = self._get_invention(inv_id)
        
        return {
            "invention_id": invention.invention_id,
            "title": invention.title,
            "specification": invention.specification,
            "claim_elements": [
                {
                    "element_id": e.element_id,
                    "description": e.description,
                    "is_essential": e.is_essential,
                }
                for e in invention.claim_elements
            ],
        }

    @tool
    def file_application(self, claims: list) -> dict:
        """File a new patent application with the given claims.

        Args:
            claims: Ordered list of claim dicts. Each dict must contain:
                - 'elements': list of element_ids (strings)
                - 'is_independent': bool
                - 'depends_on': null or int (0-based claim index for dependent claims)

        Returns:
            Dictionary with app_id and claim_summary.

        Failure conditions:
            - If claims is empty or None, returns error.
            - If any element_id is unknown, returns error.
            - State unchanged on failure.
        """
        if not claims:
            return {"error": "No claims provided. At least one claim is required."}
        
        if not isinstance(claims, list) or len(claims) == 0:
            return {"error": "No claims provided. At least one claim is required."}
        
        inv_id = self.config.episode_invention_id
        invention = self._get_invention(inv_id)
        
        valid_elements = {e.element_id for e in invention.claim_elements}
        for i, claim_spec in enumerate(claims):
            if not isinstance(claim_spec, dict):
                return {"error": f"Claim at index {i} is not a valid dict."}
            elems = claim_spec.get("elements", [])
            for eid in elems:
                if eid not in valid_elements:
                    return {"error": f"Unknown element_id '{eid}' in claim at index {i}. Valid elements: {', '.join(sorted(valid_elements))}."}
        
        app_id = self._next_app_id()
        examiner_id = _get_examiner_for_invention(inv_id)
        
        app = PatentApplication(
            app_id=app_id,
            invention_id=inv_id,
            title=invention.title,
            status="filed",
            examiner_id=examiner_id,
        )
        self.config.applications[app_id] = app
        self.config.next_claim_nums[app_id] = 1
        self.config.next_oa_nums[app_id] = 1
        self.config.awaiting_response[app_id] = False
        self.config.first_exam_pending[app_id] = True
        self.config.after_final[app_id] = False
        self.config.interview_held[app_id] = False
        
        claim_summary = []
        for i, claim_spec in enumerate(claims):
            elems = claim_spec.get("elements", [])
            is_independent = claim_spec.get("is_independent", True)
            depends_on = claim_spec.get("depends_on", None)
            
            claim_id = self._next_claim_id(app_id)
            text = _element_ids_text(elems, invention)
            
            parent_id = None
            if not is_independent and depends_on is not None:
                if 0 <= depends_on < len(claims):
                    parent_id = f"__idx_{depends_on}"
            
            claim = Claim(
                claim_id=claim_id,
                app_id=app_id,
                text=text,
                status="pending",
                is_independent=is_independent,
                parent_claim_id=parent_id,
                elements=list(elems),
            )
            self.config.claims[claim_id] = claim
            
            claim_summary.append({
                "claim_id": claim_id,
                "text": text,
                "is_independent": is_independent,
            })
        
        app_claims = sorted(
            [c for c in self.config.claims.values() if c.app_id == app_id and c.status != "canceled"],
            key=lambda c: c.claim_id,
        )
        for c in app_claims:
            if c.parent_claim_id and c.parent_claim_id.startswith("__idx_"):
                idx = int(c.parent_claim_id.replace("__idx_", ""))
                if 0 <= idx < len(app_claims):
                    c.parent_claim_id = app_claims[idx].claim_id
        
        app.status = "under_exam"
        self.config.current_app_id = app_id
        
        self._increment_calls(app_id)
        
        return {
            "app_id": app_id,
            "claim_summary": claim_summary,
        }

    @tool
    def search_prior_art(self, query: str, max_results: int = 10) -> dict:
        """Search the prior art database for references matching the query.

        Args:
            query: Free-text search query to match against titles, abstracts, and inventor names.
            max_results: Maximum number of results to return (1-20). Default 10.

        Returns:
            Dictionary with 'results' list, each with ref_id, title, type, abstract, score.

        Failure conditions:
            - Empty query returns error.
        """
        if not query or not isinstance(query, str) or query.strip() == "":
            return {"error": "Query cannot be empty."}
        
        max_results = max(1, min(20, max_results))
        query_lower = query.lower()
        
        results = []
        for ref in self.config.prior_art.values():
            score = 0
            if query_lower in ref.title.lower():
                score += 10
            if ref.abstract and query_lower in ref.abstract.lower():
                score += 5
            if ref.inventor and query_lower in ref.inventor.lower():
                score += 8
            if ref.full_text and query_lower in ref.full_text.lower():
                score += 3
            
            if score > 0:
                results.append({
                    "ref_id": ref.ref_id,
                    "title": ref.title,
                    "type": ref.type,
                    "abstract": ref.abstract,
                    "score": score,
                })
        
        results.sort(key=lambda r: (-r["score"], r["ref_id"]))
        results = results[:max_results]
        
        return {"results": results}

    @tool
    def read_prior_art(self, ref_id: str) -> dict:
        """Read the full text of a prior art reference, including disclosed elements.

        Args:
            ref_id: Reference ID (e.g., 'US-1001').

        Returns:
            Dictionary with ref_id, title, type, abstract, full_text, inventor, filing_year,
            and disclosures (list of element descriptions disclosed).

        Failure conditions:
            - If ref_id is not found, returns error. State unchanged.
        """
        if ref_id not in self.config.prior_art:
            return {"error": f"Reference '{ref_id}' not found in the prior art database."}
        
        ref = self._get_prior_art(ref_id)
        
        disclosures = []
        for app in self.config.applications.values():
            if app.is_active:
                inv_id = app.invention_id
                disclosed = ref.disclosed_elements.get(inv_id, [])
                bri_ext = ref.bri_extension.get(inv_id, [])
                if inv_id in self.config.inventions:
                    invention = self._get_invention(inv_id)
                    elem_map = {e.element_id: e.description for e in invention.claim_elements}
                    for eid in disclosed:
                        if eid in elem_map:
                            disclosures.append(elem_map[eid])
                    for eid in bri_ext:
                        if eid in elem_map:
                            disclosures.append(f"{elem_map[eid]} (broadest reasonable interpretation)")
        
        return {
            "ref_id": ref.ref_id,
            "title": ref.title,
            "type": ref.type,
            "abstract": ref.abstract,
            "full_text": ref.full_text,
            "inventor": ref.inventor,
            "filing_year": ref.filing_year,
            "disclosures": disclosures,
        }

    @tool
    def read_office_action(self, app_id: str) -> dict:
        """Read the most recent Office Action for an application.

        Args:
            app_id: Application ID.

        Returns:
            Dictionary with oa_id, action_type, issue_day, rejections, examiner_notes, and all_claims.

        Failure conditions:
            - If app_id not found, returns error.
            - If no OA has been issued yet, returns a message to advance time.
        """
        if app_id not in self.config.applications:
            return {"error": f"Application {app_id} not found."}
        
        app = self.config.applications[app_id]
        
        latest_oa = self._get_oa_for_app(app_id)
        if latest_oa is None:
            return {
                "message": f"Application {app_id} is still under examination. Use advance_time to move the prosecution forward.",
                "status": app.status,
            }
        
        all_claims = sorted(
            [c for c in self.config.claims.values() if c.app_id == app_id],
            key=lambda c: c.claim_id,
        )
        
        return {
            "oa_id": latest_oa.oa_id,
            "action_type": latest_oa.action_type,
            "issue_day": latest_oa.issue_day,
            "rejections": [
                {
                    "claim_id": r.claim_id,
                    "statute": r.statute,
                    "reasoning": r.reasoning,
                    "cited_references": list(r.cited_references),
                }
                for r in latest_oa.rejections
            ],
            "examiner_notes": latest_oa.examiner_notes,
            "all_claims": [
                {
                    "claim_id": cl.claim_id,
                    "text": cl.text,
                    "status": cl.status,
                }
                for cl in all_claims
            ],
        }

    @tool
    def advance_time(self, days: int = 30) -> dict:
        """Advance the prosecution timeline by the given number of days.

        Triggers OA generation if the application is ready.

        Args:
            days: Number of days to advance (1-90). Default 30.

        Returns:
            Dictionary with app_id, day, status, new_oa (bool), oa_summary (if generated), and message.

        Failure conditions:
            - If days is out of range (1-90), returns error.
            - If application is in allowed/abandoned state, returns message and state unchanged.
        """
        if not isinstance(days, int) or days < 1 or days > 90:
            return {"error": "Days must be an integer between 1 and 90."}
        
        app_id = self.config.current_app_id
        if not app_id or app_id not in self.config.applications:
            return {"error": "No active application found. File an application first."}
        app = self.config.applications[app_id]
        if not app.is_active:
            return {"error": f"Application {app_id} is {app.status} and no longer active."}
        
        app.filing_day += days
        
        new_oa = False
        oa_summary = None
        
        if self.config.first_exam_pending.get(app_id, False):
            delay = 30 + (sum(ord(c) for c in app_id) % 31)
            if app.filing_day >= delay:
                self.config.first_exam_pending[app_id] = False
                new_oa = True
                oa = self._generate_oa_for_app(app_id, app.filing_day)
                oa_summary = {
                    "oa_id": oa.oa_id,
                    "action_type": oa.action_type,
                    "issue_day": oa.issue_day,
                    "rejections": [
                        {"claim_id": r.claim_id, "statute": r.statute}
                        for r in oa.rejections
                    ],
                }
        
        elif self.config.awaiting_response.get(app_id, False):
            has_pending_amendments = app_id in self.config.pending_amendments and self.config.pending_amendments[app_id]
            has_pending_argument = app_id in self.config.pending_arguments and self.config.pending_arguments[app_id] is not None
            has_pending_interview = app_id in self.config.pending_interviews
            
            if has_pending_amendments or has_pending_argument or has_pending_interview:
                delay = 15 + (sum(ord(c) for c in app_id + str(app.oa_count)) % 31)
                last_oa_day = self.config.last_oa_days.get(app_id, 0)
                time_since_last_oa = app.filing_day - last_oa_day
                
                if time_since_last_oa >= delay:
                    self.config.awaiting_response[app_id] = False
                    new_oa = True
                    oa = self._generate_oa_for_app(app_id, app.filing_day)
                    oa_summary = {
                        "oa_id": oa.oa_id,
                        "action_type": oa.action_type,
                        "issue_day": oa.issue_day,
                        "rejections": [
                            {"claim_id": r.claim_id, "statute": r.statute}
                            for r in oa.rejections
                        ],
                    }
        
        if app_id in self.config.pending_interviews:
            interview = self.config.pending_interviews[app_id]
            if app.filing_day >= interview.scheduled_day:
                self.config.interview_held[app_id] = True
                self.config.pending_interviews.pop(app_id, None)
        
        self._increment_calls(app_id)
        
        return {
            "app_id": app_id,
            "day": app.filing_day,
            "status": app.status,
            "new_oa": new_oa,
            "oa_summary": oa_summary,
            "message": f"Advanced {days} days to day {app.filing_day}. Application status: {app.status}.",
        }

    @tool
    def amend_claims(self, app_id: str, amendments: list) -> dict:
        """Submit claim amendments to the examiner.

        Args:
            app_id: Application ID.
            amendments: List of amendment dicts. Each dict must contain:
                - 'claim_id': string target claim ID or 'new' for new claims
                - 'action': one of 'cancel', 'replace', 'add'
                - For 'replace'/'add': 'elements' (list of element_ids), 'is_independent' (bool),
                  'depends_on' (int or null)

        Returns:
            Dictionary with amended_claims list and entry_status.

        Failure conditions:
            - If app_id not found, returns error.
            - If claims reference unknown element_ids, returns error.
            - State unchanged on error.
        """
        err = self._validate_app_active(app_id)
        if err:
            return {"error": err}
        
        if not amendments:
            return {"error": "No amendments provided."}
        
        app = self.config.applications[app_id]
        invention = self._get_invention(app.invention_id)
        valid_elements = {e.element_id for e in invention.claim_elements}
        
        for i, amend in enumerate(amendments):
            if not isinstance(amend, dict):
                return {"error": f"Amendment at index {i} is not a valid dict."}
            
            action = amend.get("action")
            if action not in ("cancel", "replace", "add"):
                return {"error": f"Amendment at index {i}: action must be 'cancel', 'replace', or 'add'."}
            
            claim_id = amend.get("claim_id", "")
            
            if action == "cancel":
                if claim_id not in self.config.claims or self.config.claims[claim_id].app_id != app_id:
                    return {"error": f"Amendment at index {i}: claim_id '{claim_id}' not found."}
                if self.config.claims[claim_id].status == "allowed":
                    return {"error": f"Amendment at index {i}: claim '{claim_id}' is already allowed and cannot be canceled."}
            
            elif action in ("replace", "add"):
                elements = amend.get("elements", [])
                if not elements:
                    return {"error": f"Amendment at index {i}: 'elements' cannot be empty for {action} action."}
                for eid in elements:
                    if eid not in valid_elements:
                        return {"error": f"Amendment at index {i}: unknown element_id '{eid}'."}
                
                if action == "replace":
                    if claim_id not in self.config.claims or self.config.claims[claim_id].app_id != app_id:
                        return {"error": f"Amendment at index {i}: claim_id '{claim_id}' not found."}
        
        is_after_final = app.status == "final_rejected" or self.config.after_final.get(app_id, False)
        entry_status = "entered"
        
        if is_after_final:
            for amend in amendments:
                if amend.get("action") == "add":
                    entry_status = "not_entered — adding new claims after final is not permitted under 37 CFR 1.116."
                    return {
                        "amended_claims": [],
                        "entry_status": entry_status,
                    }
                if amend.get("action") == "replace":
                    claim_id = amend.get("claim_id", "")
                    existing = self.config.claims.get(claim_id)
                    if existing:
                        new_elements = set(amend.get("elements", []))
                        old_elements = set(existing.elements)
                        if not new_elements.issubset(old_elements):
                            entry_status = "not_entered — amendment broadens claim scope and is not permitted after final under 37 CFR 1.116."
                            return {
                                "amended_claims": [],
                                "entry_status": entry_status,
                            }
        
        pending = []
        for amend in amendments:
            pending.append(PendingAmendment(
                claim_id=amend.get("claim_id", ""),
                action=amend.get("action", ""),
                elements=amend.get("elements", []),
                is_independent=amend.get("is_independent", True),
                depends_on=amend.get("depends_on", None),
            ))
        
        self.config.pending_amendments[app_id] = pending
        
        self._increment_calls(app_id)
        
        amended_claims = []
        for amend in amendments:
            if amend["action"] == "cancel":
                claim = self.config.claims.get(amend["claim_id"])
                if claim:
                    amended_claims.append({
                        "claim_id": claim.claim_id,
                        "text": claim.text,
                        "status": "will be canceled",
                    })
            elif amend["action"] == "replace":
                claim = self.config.claims.get(amend["claim_id"])
                if claim:
                    new_text = _element_ids_text(amend.get("elements", []), invention)
                    amended_claims.append({
                        "claim_id": claim.claim_id,
                        "text": new_text,
                        "status": "will be amended",
                    })
            elif amend["action"] == "add":
                new_text = _element_ids_text(amend.get("elements", []), invention)
                amended_claims.append({
                    "claim_id": "new",
                    "text": new_text,
                    "status": "will be added",
                })
        
        return {
            "amended_claims": amended_claims,
            "entry_status": entry_status,
        }

    @tool
    def submit_argument(self, app_id: str, argument_text: str, target_claim_ids: Optional[list] = None) -> dict:
        """Submit a written legal argument responding to the most recent Office Action.

        Args:
            app_id: Application ID.
            argument_text: Free-text legal argument.
            target_claim_ids: Optional list of claim_ids to address. None means all rejected claims.

        Returns:
            Dictionary with submitted status, argument preview, and target claims.

        Failure conditions:
            - If no OA is pending response, returns a message.
            - If app_id not found, returns error.
            - State unchanged on error.
        """
        err = self._validate_app_active(app_id)
        if err:
            return {"error": err}
        
        if not self.config.awaiting_response.get(app_id, False):
            return {"error": "No Office Action is pending response. There is nothing to respond to."}
        
        if not argument_text or not isinstance(argument_text, str) or argument_text.strip() == "":
            return {"error": "Argument text cannot be empty."}
        
        pending_arg = PendingArgument(
            argument_text=argument_text,
            target_claim_ids=list(target_claim_ids) if target_claim_ids else None,
        )
        self.config.pending_arguments[app_id] = pending_arg
        
        self._increment_calls(app_id)
        
        return {
            "submitted": True,
            "argument_preview": argument_text[:200],
            "target_claims": target_claim_ids,
        }

    @tool
    def request_interview(self, app_id: str, topics: Optional[list] = None) -> dict:
        """Schedule an examiner interview.

        The interview occurs on the next advance_time call (adds 7 days). Improves
        the probability the examiner will be receptive to subsequent arguments/amendments.

        Args:
            app_id: Application ID.
            topics: Optional list of topic strings (e.g., 'claim_construction', 'prior_art_combination').

        Returns:
            Dictionary with interview_scheduled status, scheduled_day, and tips.

        Failure conditions:
            - If interview already scheduled and not yet held, returns a message.
            - If application is in allowed/abandoned state, returns error.
            - State unchanged on error.
        """
        err = self._validate_app_active(app_id)
        if err:
            return {"error": err}
        
        if app_id in self.config.pending_interviews:
            return {"error": "An interview is already scheduled and has not yet been held."}
        
        app = self.config.applications[app_id]
        scheduled_day = app.filing_day + 7
        
        interview = PendingInterview(
            topics=list(topics) if topics else None,
            scheduled_day=scheduled_day,
        )
        self.config.pending_interviews[app_id] = interview
        
        self._increment_calls(app_id)
        
        return {
            "interview_scheduled": True,
            "scheduled_day": scheduled_day,
            "tips": "Prepare your claim construction arguments. Be ready to discuss how your claims distinguish over the cited prior art.",
        }

    @tool
    def file_rce(self, app_id: str) -> dict:
        """File a Request for Continued Examination.

        Resets the application to pre-final state. Consumes 30 tool calls and advances
        time by 30 days.

        Args:
            app_id: Application ID.

        Returns:
            Dictionary with app_id, status, message, and days_advanced.

        Failure conditions:
            - If application is not in 'final_rejected' status, returns error.
            - If app_id not found, returns error.
            - State unchanged on error.
        """
        if app_id not in self.config.applications:
            return {"error": f"Application {app_id} not found."}
        
        app = self.config.applications[app_id]
        
        if app.status != "final_rejected":
            return {"error": "RCE not applicable at this stage. Application must be in 'final_rejected' status."}
        
        app.status = "under_exam"
        app.oa_count = 0
        app.filing_day += 30
        app.total_calls += 30
        self.config.after_final[app_id] = False
        self.config.awaiting_response[app_id] = False
        self.config.first_exam_pending[app_id] = True
        
        for claim in self.config.claims.values():
            if claim.app_id == app_id and claim.status != "canceled" and claim.status != "allowed":
                claim.status = "pending"
                claim.rejection_reasoning = None
        
        self.config.pending_amendments.pop(app_id, None)
        self.config.pending_arguments.pop(app_id, None)
        self.config.pending_interviews.pop(app_id, None)
        
        if app.total_calls >= app.call_limit:
            app.is_active = False
            app.status = "abandoned"
        
        self._increment_calls(app_id)
        
        return {
            "app_id": app_id,
            "status": app.status,
            "message": "Request for Continued Examination filed. A fresh examination will begin.",
            "days_advanced": 30,
        }

    @tool
    def status(self, app_id: str) -> dict:
        """Return full application status summary.

        Args:
            app_id: Application ID.

        Returns:
            Dictionary with app_id, status, day, total_calls, examiner_name, claim_summary,
            oa_history, and is_active.

        Failure conditions:
            - If app_id not found, returns error.
        """
        if app_id not in self.config.applications:
            return {"error": f"Application {app_id} not found."}
        
        app = self.config.applications[app_id]
        
        examiner_name = "Not yet assigned"
        if app.examiner_id and app.examiner_id in self.config.examiners:
            examiner_name = self.config.examiners[app.examiner_id].name
        
        all_claims = sorted(
            [c for c in self.config.claims.values() if c.app_id == app_id],
            key=lambda c: c.claim_id,
        )
        
        app_oas = sorted(
            [oa for oa in self.config.office_actions.values() if oa.app_id == app_id],
            key=lambda oa: oa.issue_day,
        )
        
        return {
            "app_id": app.app_id,
            "status": app.status,
            "day": app.filing_day,
            "total_calls": app.total_calls,
            "examiner_name": examiner_name,
            "claim_summary": [
                {
                    "claim_id": cl.claim_id,
                    "text": cl.text,
                    "status": cl.status,
                }
                for cl in all_claims
            ],
            "oa_history": [
                {
                    "oa_id": oa.oa_id,
                    "action_type": oa.action_type,
                    "issue_day": oa.issue_day,
                    "rejection_count": len(oa.rejections),
                }
                for oa in app_oas
            ],
            "is_active": app.is_active,
        }

    @tool
    def declare_success(self, app_id: str) -> dict:
        """Attempt to declare that the patent has been successfully obtained.

        Precondition: all non-canceled claims must have status 'allowed' and the
        latest OA must be a 'notice_of_allowance'.

        Args:
            app_id: Application ID.

        Returns:
            Dictionary with success status and message.

        Failure conditions:
            - If preconditions are not met, returns informative refusal. State unchanged.
        """
        if app_id not in self.config.applications:
            return {"error": f"Application {app_id} not found."}
        
        app = self.config.applications[app_id]
        
        # If already in allowed state with all claims allowed, return success immediately
        if app.status == "allowed":
            active_claims = [c for c in self.config.claims.values() if c.app_id == app_id and c.status != "canceled"]
            non_allowed = [c for c in active_claims if c.status != "allowed"]
            if not non_allowed:
                return {
                    "success": True,
                    "message": f"Patent already granted for application {app_id}! All claims have been allowed.",
                }
        
        if not app.is_active:
            return {"success": False, "message": f"Application is {app.status} and no longer active."}
        
        latest_oa = self._get_oa_for_app(app_id)
        if not latest_oa or latest_oa.action_type != "notice_of_allowance":
            return {
                "success": False,
                "message": "The latest Office Action is not a Notice of Allowance. All claims must be allowed first."
            }
        
        active_claims = [c for c in self.config.claims.values() if c.app_id == app_id and c.status != "canceled"]
        non_allowed = [c for c in active_claims if c.status != "allowed"]
        
        if non_allowed:
            non_allowed_details = [
                f"Claim {c.claim_id} is still {c.status}"
                for c in non_allowed
            ]
            return {
                "success": False,
                "message": "Not all claims are allowed. " + "; ".join(non_allowed_details),
            }
        
        app.is_active = False
        app.status = "allowed"
        
        self._increment_calls(app_id)
        
        return {
            "success": True,
            "message": f"Patent granted for application {app_id}! All claims have been allowed.",
        }


DATABASE_SCHEMA = [
    ClaimElement,
    Invention,
    PriorArtReference,
    Examiner,
    PatentApplication,
    Claim,
    Rejection,
    OfficeAction,
    TeachingAwayEntry,
    UnexpectedResultEntry,
    PendingAmendment,
    PendingArgument,
    PendingInterview,
    ClaimCraftState,
]

TOOL_CLASS = ClaimCraft
