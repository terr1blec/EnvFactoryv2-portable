"""Travis County Fire Marshal's Office — Grants & Smart Detection Pilot Workstation.

Single-user county workstation for researching FEMA FP&S/AFG and Texas grant programs,
building a smart-detection/IoT pilot cost model, running vendor outreach, and drafting
the pilot proposal memo and leadership briefing deck.

Environment date: Monday, June 8, 2026 (inside the FY2025 FEMA fire-grant window,
which closes June 22, 2026 at 5:00 p.m. ET).
"""

import ast
import base64
import operator
import re
from datetime import date
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

COST_MODEL_LINE_ITEMS = [
    "Sensor node hardware (50 units)",
    "Gateways (5 units)",
    "Mount hardware (tree nails/masts)",
    "Solar/battery power",
    "Cellular data plans (annual)",
    "Cloud platform subscription (annual)",
    "Installation labor",
    "Integration & configuration",
    "Training (staff)",
    "Project management",
    "Contingency (10%)",
    "Permits & insurance",
    "Annual maintenance (Yr 2-5)",
    "Replacement reserve",
    "FEMA share (85%)",
    "Local match (15%)",
]

VENDOR_DATA = [
    {
        "vendor_key": "siemens",
        "name": "Siemens Smart Infrastructure",
        "brand_product": "Cerberus PRO, Cerberus Nova",
        "technology": "IoT multi-sensor detection, ASAplus, cloud digital services",
        "connectivity": "IP/cloud (Cerberus Cloud)",
        "website": "https://www.siemens.com/en-us/products/cerberus/pro",
        "contact_email": "info@siemens.com",
        "contact_name": "Cerberus Product Team",
        "notes": "Established building fire detection vendor; strong integration with existing systems.",
    },
    {
        "vendor_key": "honeywell",
        "name": "Honeywell Building Technologies",
        "brand_product": "Notifier, Connected Life Safety Services (CLSS)",
        "technology": "addressable fire panels + CLSS cloud platform, CLSS Gateway",
        "connectivity": "IP gateway/cloud",
        "website": "https://fire.honeywell.com",
        "contact_email": "info@honeywell.com",
        "contact_name": "Notifier/CLSS Team",
        "notes": "Cloud-connected life safety platform; good fit for county facilities.",
    },
    {
        "vendor_key": "bosch",
        "name": "Bosch Building Technologies",
        "brand_product": "AVIOTEC video fire detection, FPA-5000/1200",
        "technology": "AI video smoke/flame detection (deep learning)",
        "connectivity": "IP video + LSN bus",
        "website": "https://www.boschbuildingtechnologies.com/lifesafetysystems/en/products/fire-and-smoke-detection-camera",
        "contact_email": "info@bosch.com",
        "contact_name": "AVIOTEC Team",
        "notes": "AI video detection for perimeter and remote sites.",
    },
    {
        "vendor_key": "johnson_controls",
        "name": "Johnson Controls",
        "brand_product": "Simplex 4100ES / 4010ES",
        "technology": "addressable detection + voice notification",
        "connectivity": "networkable/IP",
        "website": "https://www.johnsoncontrols.com/fire-detection/control-units",
        "contact_email": "info@johnsoncontrols.com",
        "contact_name": "Simplex Fire Team",
        "notes": "Traditional addressable panels; strong service network.",
    },
    {
        "vendor_key": "dryad",
        "name": "Dryad Networks",
        "brand_product": "Silvanet (Gen-4-Pro)",
        "technology": "ultra-early wildfire gas sensors (CO, VOC, particulates), 80 m radius, solar 15-yr",
        "connectivity": "LoRaWAN mesh + satellite/cellular backhaul",
        "website": "https://www.dryad.net/silvanet",
        "contact_email": "info@dryad.net",
        "contact_name": "Silvanet Product Team",
        "notes": "Wildfire-specific IoT sensor network suited to WUI pilot.",
    },
    {
        "vendor_key": "pano_ai",
        "name": "Pano AI",
        "brand_product": "Pano AI camera network",
        "technology": "360° UHD + 30x optical zoom, AI smoke detection, ~10 mi radius",
        "connectivity": "cellular/satellite",
        "website": "https://www.pano.ai/solution",
        "contact_email": "info@pano.ai",
        "contact_name": "Pano AI Solutions Team",
        "notes": "Camera network with 24/7 monitoring service; strong for wide-area coverage.",
    },
    {
        "vendor_key": "ororatech",
        "name": "OroraTech",
        "brand_product": "satellite wildfire detection",
        "technology": "thermal IR satellite constellation",
        "connectivity": "satellite",
        "website": "https://www.ororatech.com",
        "contact_email": "info@ororatech.com",
        "contact_name": "OroraTech Team",
        "notes": "Satellite-based detection; broad coverage, higher latency.",
    },
    {
        "vendor_key": "smoked",
        "name": "SmokeD",
        "brand_product": "AI smoke-detection cameras",
        "technology": "AI vision on existing cameras",
        "connectivity": "IP",
        "website": "https://www.smoked.eu",
        "contact_email": "info@smoked.eu",
        "contact_name": "SmokeD Team",
        "notes": "Low-cost retrofit on existing camera infrastructure.",
    },
    {
        "vendor_key": "technosylva",
        "name": "Technosylva",
        "brand_product": "Wildfire Analyst",
        "technology": "wildfire risk modeling/analytics",
        "connectivity": "cloud SaaS",
        "website": "https://www.technosylva.com",
        "contact_email": "info@technosylva.com",
        "contact_name": "Wildfire Analyst Team",
        "notes": "Risk modeling complements detection sensors.",
    },
    {
        "vendor_key": "firescout",
        "name": "FireScout",
        "brand_product": "FireScout AI cameras",
        "technology": "AI camera smoke detection network",
        "connectivity": "cellular/IP",
        "website": "https://www.firescout.ai",
        "contact_email": "info@firescout.ai",
        "contact_name": "FireScout Team",
        "notes": "Camera network with AI smoke detection.",
    },
    {
        "vendor_key": "n5_sensors",
        "name": "N5 Sensors",
        "brand_product": "chemical/gas fire sensors",
        "technology": "micro gas sensing for early fire",
        "connectivity": "mesh/IoT",
        "website": "https://www.n5sensors.com",
        "contact_email": "info@n5sensors.com",
        "contact_name": "N5 Sensors Team",
        "notes": "Compact gas sensing; early fire detection.",
    },
    {
        "vendor_key": "envirovision",
        "name": "Ai4R / Envirovision",
        "brand_product": "Envirovision fire-detection AI",
        "technology": "AI video fire detection",
        "connectivity": "IP",
        "website": "https://www.envirovision.com",
        "contact_email": "info@envirovision.com",
        "contact_name": "Envirovision Team",
        "notes": "AI video detection platform.",
    },
]

GRANT_DATA = [
    {
        "program_key": "afg",
        "name": "Assistance to Firefighters Grant (AFG)",
        "agency": "DHS/FEMA",
        "opportunity_number": "DHS-25-GPD-043-00-99",
        "portal": "fema_go",
        "fy": "FY2025",
        "funding_total": None,
        "application_open": "2026-05-19",
        "application_close": "2026-06-22",
        "cost_share_pct": 0.15,
        "eligibility": ["Local fire departments", "County fire prevention organizations"],
        "activity_categories": ["Equipment", "Vehicles", "Training", "Wellness and fitness"],
        "url": "https://www.fema.gov/grants/preparedness/firefighters",
        "status": "researching",
    },
    {
        "program_key": "safer",
        "name": "Staffing for Adequate Fire and Emergency Response (SAFER)",
        "agency": "DHS/FEMA",
        "opportunity_number": "DHS-25-GPD-042-00-99",
        "portal": "fema_go",
        "fy": "FY2025",
        "funding_total": None,
        "application_open": "2026-05-19",
        "application_close": "2026-06-22",
        "cost_share_pct": 0.15,
        "eligibility": ["Fire departments", "Volunteer fire departments"],
        "activity_categories": ["Hiring", "Recruitment and retention"],
        "url": "https://www.fema.gov/grants/preparedness/firefighters/staffing",
        "status": "researching",
    },
    {
        "program_key": "fps_prevention",
        "name": "Fiscal Year 2025 Fire Prevention and Safety (FP&S) Grant Program — Fire Prevention Activities",
        "agency": "DHS/FEMA",
        "opportunity_number": "DHS-25-GPD-044-00-99",
        "portal": "fema_go",
        "fy": "FY2025",
        "funding_total": 32400000.0,
        "application_open": "2026-05-19",
        "application_close": "2026-06-22",
        "cost_share_pct": 0.15,
        "eligibility": [
            "Federal, state, local, and tribal fire departments",
            "State fire training academies",
            "County fire prevention organizations",
        ],
        "activity_categories": [
            "Fire prevention education",
            "Code enforcement",
            "Arson investigation",
            "Firefighter safety research and development",
        ],
        "url": "https://www.fema.gov/grants/preparedness/firefighters/safety-awards",
        "status": "researching",
    },
    {
        "program_key": "fps_research",
        "name": "Fiscal Year 2025 Fire Prevention and Safety (FP&S) Grant Program — Research & Development",
        "agency": "DHS/FEMA",
        "opportunity_number": "DHS-25-GPD-044-00-99",
        "portal": "fema_go",
        "fy": "FY2025",
        "funding_total": None,
        "application_open": "2026-05-19",
        "application_close": "2026-06-22",
        "cost_share_pct": 0.15,
        "eligibility": ["Fire departments", "State fire training academies", "Research institutions"],
        "activity_categories": ["Firefighter safety research", "Fire prevention R&D"],
        "url": "https://www.fema.gov/grants/preparedness/firefighters/safety-awards",
        "status": "researching",
    },
    {
        "program_key": "tfs_rvfda",
        "name": "Rural VFD Assistance Program (RVFDAP)",
        "agency": "Texas A&M Forest Service",
        "opportunity_number": "TFS-RVFDAP-FY2026",
        "portal": "tfs",
        "fy": "FY2026",
        "funding_total": 17600000.0,
        "application_open": "2026-08-01",
        "application_close": "2026-10-01",
        "cost_share_pct": 0.25,
        "eligibility": ["Volunteer fire departments", "Rural fire departments"],
        "activity_categories": ["Firefighting vehicles", "Fire/rescue equipment", "Protective clothing", "Dry hydrants"],
        "url": "https://tfsweb.tamu.edu",
        "status": "researching",
    },
    {
        "program_key": "tdem_shsp",
        "name": "State Homeland Security Program (SHSP)",
        "agency": "Texas Division of Emergency Management",
        "opportunity_number": "TDEM-SHSP-FY2026",
        "portal": "tdem",
        "fy": "FY2026",
        "funding_total": None,
        "application_open": "2026-03-01",
        "application_close": "2026-05-15",
        "cost_share_pct": 0.25,
        "eligibility": ["State agencies", "Local governments"],
        "activity_categories": ["Homeland security preparedness", "Emergency operations"],
        "url": "https://tdem.texas.gov",
        "status": "researching",
    },
    {
        "program_key": "tdem_empg",
        "name": "Emergency Management Performance Grant (EMPG)",
        "agency": "Texas Division of Emergency Management",
        "opportunity_number": "TDEM-EMPG-FY2026",
        "portal": "tdem",
        "fy": "FY2026",
        "funding_total": None,
        "application_open": "2026-03-01",
        "application_close": "2026-05-15",
        "cost_share_pct": 0.25,
        "eligibility": ["State agencies", "Local governments"],
        "activity_categories": ["Emergency management planning", "Training and exercises"],
        "url": "https://tdem.texas.gov",
        "status": "researching",
    },
    {
        "program_key": "fema_bric",
        "name": "Building Resilient Infrastructure and Communities (BRIC)",
        "agency": "DHS/FEMA",
        "opportunity_number": "DHS-25-GPD-001-00-99",
        "portal": "fema_go",
        "fy": "FY2025",
        "funding_total": None,
        "application_open": "2026-09-01",
        "application_close": "2026-11-30",
        "cost_share_pct": 0.25,
        "eligibility": ["State governments", "Local governments", "Tribal governments"],
        "activity_categories": ["Mitigation projects", "Capability and capacity building"],
        "url": "https://www.fema.gov/grants/mitigation/building-resilient-infrastructure-communities",
        "status": "researching",
    },
    {
        "program_key": "fema_hmgp",
        "name": "Hazard Mitigation Grant Program (HMGP)",
        "agency": "DHS/FEMA",
        "opportunity_number": "DHS-HMGP-2026",
        "portal": "fema_go",
        "fy": "FY2026",
        "funding_total": None,
        "application_open": "2026-01-01",
        "application_close": "2026-12-31",
        "cost_share_pct": 0.25,
        "eligibility": ["State governments", "Local governments", "Tribal governments"],
        "activity_categories": ["Hazard mitigation projects"],
        "url": "https://www.fema.gov/grants/mitigation/hazard-mitigation",
        "status": "researching",
    },
    {
        "program_key": "capcog",
        "name": "CAPCOG Regional Funding & Grants",
        "agency": "Capital Area Council of Governments",
        "opportunity_number": "CAPCOG-2026",
        "portal": "capcog",
        "fy": "FY2026",
        "funding_total": None,
        "application_open": "2026-01-01",
        "application_close": "2026-12-31",
        "cost_share_pct": 0.5,
        "eligibility": ["Local governments", "Nonprofits"],
        "activity_categories": ["Regional planning", "Public safety", "Economic development"],
        "url": "https://capcog.org/services/funding-grants",
        "status": "researching",
    },
    {
        "program_key": "tx_sfm",
        "name": "TDI State Fire Marshal — Code/Training (non-grant)",
        "agency": "Texas Department of Insurance",
        "opportunity_number": "N/A",
        "portal": "grants_gov",
        "fy": "FY2026",
        "funding_total": None,
        "application_open": None,
        "application_close": None,
        "cost_share_pct": 0.0,
        "eligibility": [],
        "activity_categories": ["Code enforcement", "Training"],
        "url": "https://www.tdi.texas.gov/fire/",
        "status": "researching",
    },
    {
        "program_key": "teex_tfs",
        "name": "TEEX/TFS Assistance & Training Programs",
        "agency": "Texas A&M Engineering Extension Service / Texas A&M Forest Service",
        "opportunity_number": "TEEX-TFS-2026",
        "portal": "tfs",
        "fy": "FY2026",
        "funding_total": None,
        "application_open": "2026-01-01",
        "application_close": "2026-12-31",
        "cost_share_pct": 0.1,
        "eligibility": ["Fire departments", "Emergency responders"],
        "activity_categories": ["Training", "Assistance"],
        "url": "https://teex.org/assistance-programs",
        "status": "researching",
    },
]

CONTACT_DATA = [
    {"contact_id": "c_fire_marshal", "name": "Fire Marshal", "organization": "Travis County Fire Marshal's Office", "role": "Fire Marshal", "email": "firemarshal@traviscountytx.gov", "phone": "(512) 854-9488", "notes": "FMO executive; supervisor for grants work."},
    {"contact_id": "c_deputy_prevention", "name": "Deputy Fire Marshal – Prevention", "organization": "Travis County Fire Marshal's Office", "role": "Deputy Fire Marshal", "email": "deputyprevention@traviscountytx.gov", "phone": "(512) 854-9488", "notes": "Leads fire prevention education."},
    {"contact_id": "c_grants_self", "name": "Fire Prevention Specialist / Grants Coordinator", "organization": "Travis County Fire Marshal's Office", "role": "Grants Coordinator", "email": "fireprevention@traviscountytx.gov", "phone": "(512) 854-9488", "notes": "Workstation user."},
    {"contact_id": "c_oem", "name": "Travis County Office of Emergency Management", "organization": "Travis County OEM", "role": "Director", "email": "oem@traviscountytx.gov", "phone": "(512) 854-7000", "notes": "Coordinates burn-ban and wildfire response messaging."},
    {"contact_id": "c_atcems", "name": "Austin-Travis County EMS", "organization": "ATCEMS", "role": "EMS Chief", "email": "atcems@austintexas.gov", "phone": "(512) 978-0000", "notes": "Regional public-safety partner."},
    {"contact_id": "c_its", "name": "Travis County ITS Help Desk", "organization": "Travis County ITS", "role": "Help Desk", "email": "itshelp@traviscountytx.gov", "phone": "(512) 854-9175", "notes": "County IT support."},
    {"contact_id": "c_auditor", "name": "Travis County Auditor – Grants", "organization": "Travis County Auditor's Office", "role": "Grants Auditor", "email": "grantauditor@traviscountytx.gov", "phone": "(512) 854-9000", "notes": "Reviews grant budgets and cost share."},
    {"contact_id": "c_capcog", "name": "CAPCOG Regional Planner", "organization": "Capital Area Council of Governments", "role": "Regional Planner", "email": "planner@capcog.org", "phone": "(512) 916-6000", "notes": "Regional funding and planning."},
    {"contact_id": "c_tfs", "name": "Texas A&M Forest Service Region Lead", "organization": "Texas A&M Forest Service", "role": "Region Lead", "email": "regionlead@tfs.tamu.edu", "phone": "(979) 458-6600", "notes": "RVFDAP coordinator for region."},
    {"contact_id": "c_sfm", "name": "TDI State Fire Marshal's Office", "organization": "Texas Department of Insurance", "role": "SFMO Liaison", "email": "sfm@tdi.texas.gov", "phone": "(512) 676-6000", "notes": "Code/training reference."},
    {"contact_id": "c_tdem", "name": "TDEM Grants", "organization": "Texas Division of Emergency Management", "role": "Grants Manager", "email": "grants@tdem.texas.gov", "phone": "(512) 424-2000", "notes": "SHSP/EMPG program contact."},
    {"contact_id": "c_commissioners", "name": "County Commissioners Court liaison", "organization": "Travis County", "role": "Liaison", "email": "commissioners@traviscountytx.gov", "phone": "(512) 854-9000", "notes": "Briefing to Commissioners Court."},
]

PAGES = {
    "https://www.fema.gov/grants/preparedness/firefighters/safety-awards": (
        "Fire Prevention and Safety (FP&S)",
        "Fire Prevention and Safety (FP&S)\nThe Fire Prevention and Safety (FP&S) Grants are part of the Assistance to Firefighters Grants (AFG) and support projects that enhance the safety of the public and firefighters with respect to fire and fire-related hazards. The primary goal is to reduce injury and prevent death among high-risk populations. FP&S application periods open Tuesday, May 19, at 9 a.m. ET and close Monday, June 22, at 5 p.m. ET. FEMA has developed a cost-share calculator tool in order to assist applicants with determining their cost share.",
    ),
    "https://content.govdelivery.com/accounts/USDHSFEMA/bulletins/41bc7be": (
        "FEMA announces $648 million for FY2025 fire grant programs",
        "FEMA and DHS announced $648 million for the FY2025 Assistance to Firefighters Grant, SAFER, and FP&S programs. The FP&S application period opens Tuesday, May 19, 2026 at 9:00 a.m. ET and closes Monday, June 22, 2026 at 5:00 p.m. ET. Late submissions are never accepted.",
    ),
    "https://www.iafc.org/blogs/blog/iafc/2026/05/20/fema-announces-$648-million-for-fy2025-fire-grant-programs": (
        "FEMA announces $648 million for FY2025 fire grant programs",
        "Of the $648 million available for FY2025 AFG, SAFER, and FP&S, $32.4 million is allocated to the Fire Prevention and Safety program. Applications open May 19, 2026 and close June 22, 2026 at 5:00 p.m. ET.",
    ),
    "https://www.fema.gov/grants/guidance-tools/fema-go": (
        "FEMA GO (FEMA Grants Outcomes)",
        "FEMA GO is the FY2025 submission platform for AFG, SAFER, and FP&S applications. Applicants need SAM.gov registration with a UEI and a FEMA GO account. Draft narratives are prepared offline and submitted through the portal before the close date.",
    ),
    "https://tfsweb.tamu.edu/texas-am-forest-service-awards-17-million-to-texas-fire-departments": (
        "Texas A&M Forest Service Awards $17 Million to Texas Fire Departments",
        "The FY2026 Rural VFD Assistance Program round awarded approximately $17.6 million across 687 equipment grants and 66 dry-hydrant grants on December 5, 2025. The next round is a future submission target for phase-2 funding.",
    ),
    "https://tfsweb.tamu.edu": (
        "Texas A&M Forest Service",
        "Texas A&M Forest Service administers the Rural VFD Assistance Program (RVFDAP), a matching grant for firefighting vehicles, fire/rescue equipment, protective clothing, and dry hydrants. Local match is required per program guidelines.",
    ),
    "https://capcog.org/services/funding-grants": (
        "CAPCOG Funding & Grants",
        "The Capital Area Council of Governments provides regional funding and grant coordination for local governments in the Austin-Central Texas region, including public-safety planning and wildfire mitigation support.",
    ),
    "https://www.dryad.net/silvanet": (
        "Dryad Networks — Silvanet",
        "Silvanet delivers ultra-early wildfire detection using solar-powered gas sensors that detect CO, VOC, and particulates. Detection radius is up to 80 m per sensor, with 15-year solar power and LoRaWAN mesh with satellite/cellular backhaul.",
    ),
    "https://www.pano.ai/solution": (
        "Pano AI — Solution",
        "Pano AI operates an AI-powered camera network for wildfire detection: 360° UHD and 30x optical zoom cameras with AI smoke detection, roughly 10-mile radius coverage per camera, and cellular/satellite connectivity.",
    ),
    "https://www.siemens.com/en-us/products/cerberus/pro": (
        "Siemens — Cerberus PRO",
        "Cerberus PRO is an IoT-enabled fire detection system with ASAplus multi-sensor technology and Cerberus Cloud digital services for remote monitoring and diagnostics.",
    ),
    "https://fire.honeywell.com": (
        "Honeywell — Notifier & Connected Life Safety Services",
        "Honeywell's Notifier addressable fire panels pair with the Connected Life Safety Services (CLSS) cloud platform and CLSS Gateway for IP/cloud connectivity and remote life-safety management.",
    ),
    "https://www.boschbuildingtechnologies.com/lifesafetysystems/en/products/fire-and-smoke-detection-camera": (
        "Bosch — AVIOTEC",
        "Bosch AVIOTEC uses deep-learning video analysis to detect smoke and flame on existing IP camera infrastructure, integrated with FPA-5000/1200 control panels via LSN bus.",
    ),
    "https://www.johnsoncontrols.com/fire-detection/control-units": (
        "Johnson Controls — Simplex Fire",
        "Johnson Controls Simplex 4100ES/4010ES addressable detection systems support voice notification and are networkable over IP for enterprise fire safety.",
    ),
    "https://www.ororatech.com": (
        "OroraTech — satellite wildfire detection",
        "OroraTech uses a thermal infrared satellite constellation to detect wildfires from orbit, offering broad area coverage with satellite downlink.",
    ),
    "https://www.smoked.eu": (
        "SmokeD — AI smoke-detection cameras",
        "SmokeD applies AI vision to existing cameras for early smoke detection, with IP connectivity and a low-cost retrofit model.",
    ),
    "https://www.technosylva.com": (
        "Technosylva — Wildfire Analyst",
        "Technosylva Wildfire Analyst provides wildfire risk modeling and analytics as a cloud SaaS, complementing ground- and camera-based detection.",
    ),
    "https://www.firescout.ai": (
        "FireScout — AI cameras",
        "FireScout operates an AI camera smoke-detection network with cellular/IP connectivity for wide-area wildfire monitoring.",
    ),
    "https://www.n5sensors.com": (
        "N5 Sensors — chemical/gas fire sensors",
        "N5 Sensors builds compact micro gas-sensing fire detectors for early fire detection over mesh/IoT networks.",
    ),
    "https://www.envirovision.com": (
        "Envirovision — fire-detection AI",
        "Ai4R/Envirovision offers AI video fire detection software for IP camera feeds.",
    ),
    "https://traviscountytx.gov/fire-marshal": (
        "Travis County Fire Marshal's Office",
        "The Travis County Fire Marshal's Office provides fire investigations, inspections, code enforcement, and fire prevention education in unincorporated Travis County. The county sits in a wildfire-prone wildland-urban interface with seasonal burn bans.",
    ),
}

TOO_LARGE_URLS = {
    "https://example.com/very-large-document",
}

SEARCH_INDEX = [
    {
        "keywords": ["fema", "fire grant", "fire prevention", "fp&s", "afg", "safer", "$648", "648 million", "firefighter grants"],
        "results": [
            {"title": "FEMA announces $648 million for FY2025 fire grant programs", "url": "https://content.govdelivery.com/accounts/USDHSFEMA/bulletins/41bc7be", "snippet": "Open May 19 ... close June 22 ... $648M for AFG, SAFER, FP&S", "date": "2026-05-20"},
            {"title": "Fire Prevention and Safety (FP&S)", "url": "https://www.fema.gov/grants/preparedness/firefighters/safety-awards", "snippet": "FP&S supports projects that enhance public and firefighter safety; application closes June 22, 2026 at 5 p.m. ET.", "date": "2026-05-18"},
            {"title": "Assistance to Firefighters Grants (AFG)", "url": "https://www.fema.gov/grants/preparedness/firefighters", "snippet": "AFG awards grants for equipment, training, and vehicles; FY2025 window May 19 - June 22, 2026.", "date": "2026-05-18"},
            {"title": "IAFC: FEMA announces $648 million for FY2025 fire grant programs", "url": "https://www.iafc.org/blogs/blog/iafc/2026/05/20/fema-announces-$648-million-for-fy2025-fire-grant-programs", "snippet": "$32.4M of the FY2025 total is allocated to FP&S.", "date": "2026-05-20"},
        ],
    },
    {
        "keywords": ["fema go", "go.fema.gov", "sam.gov", "uei"],
        "results": [
            {"title": "FEMA GO (FEMA Grants Outcomes)", "url": "https://www.fema.gov/grants/guidance-tools/fema-go", "snippet": "FEMA GO is the FY2025 submission platform; applicants need SAM.gov registration with a UEI.", "date": "2026-05-01"},
        ],
    },
    {
        "keywords": ["tfs", "rvfdap", "texas a&m forest service", "rural vfd", "texas fire departments"],
        "results": [
            {"title": "Texas A&M Forest Service Awards $17 Million to Texas Fire Departments", "url": "https://tfsweb.tamu.edu/texas-am-forest-service-awards-17-million-to-texas-fire-departments", "snippet": "FY2026 RVFDAP round awarded ~$17.6M across 687 equipment and 66 dry-hydrant grants (Dec 5, 2025).", "date": "2025-12-05"},
            {"title": "Rural VFD Assistance Program (RVFDAP)", "url": "https://tfsweb.tamu.edu", "snippet": "Matching grant for firefighting vehicles, equipment, protective clothing, and dry hydrants.", "date": "2026-01-15"},
        ],
    },
    {
        "keywords": ["capcog", "capital area council"],
        "results": [
            {"title": "CAPCOG Funding & Grants", "url": "https://capcog.org/services/funding-grants", "snippet": "Regional grants and planning programs across the Capital Area.", "date": "2026-02-01"},
        ],
    },
    {
        "keywords": ["tdem", "shsp", "empg", "texas division of emergency"],
        "results": [
            {"title": "TDEM Grants", "url": "https://tdem.texas.gov", "snippet": "State Homeland Security Program and Emergency Management Performance Grant guidance.", "date": "2026-03-01"},
        ],
    },
    {
        "keywords": ["burn ban", "travis county fire marshal", "traviscountytx", "wildfire"],
        "results": [
            {"title": "Travis County Fire Marshal's Office", "url": "https://traviscountytx.gov/fire-marshal", "snippet": "Fire prevention, inspections, investigations, and wildfire safety in unincorporated Travis County.", "date": "2026-05-28"},
        ],
    },
    {
        "keywords": ["dryad", "silvanet"],
        "results": [
            {"title": "Dryad Networks — Silvanet", "url": "https://www.dryad.net/silvanet", "snippet": "Ultra-early wildfire detection with solar-powered gas sensors and LoRaWAN mesh.", "date": "2026-05-01"},
        ],
    },
    {
        "keywords": ["pano", "pano ai"],
        "results": [
            {"title": "Pano AI — Solution", "url": "https://www.pano.ai/solution", "snippet": "AI camera network for wildfire detection with 24/7 monitoring.", "date": "2026-04-20"},
        ],
    },
    {
        "keywords": ["siemens", "cerberus"],
        "results": [
            {"title": "Siemens — Cerberus PRO", "url": "https://www.siemens.com/en-us/products/cerberus/pro", "snippet": "IoT multi-sensor detection with cloud digital services.", "date": "2026-04-10"},
        ],
    },
    {
        "keywords": ["honeywell", "notifier", "clss"],
        "results": [
            {"title": "Honeywell — Notifier & CLSS", "url": "https://fire.honeywell.com", "snippet": "Addressable fire panels with cloud-connected life safety services.", "date": "2026-04-12"},
        ],
    },
    {
        "keywords": ["bosch", "aviotec"],
        "results": [
            {"title": "Bosch — AVIOTEC", "url": "https://www.boschbuildingtechnologies.com/lifesafetysystems/en/products/fire-and-smoke-detection-camera", "snippet": "AI video fire detection using deep learning.", "date": "2026-04-08"},
        ],
    },
    {
        "keywords": ["johnson controls", "simplex"],
        "results": [
            {"title": "Johnson Controls — Simplex Fire", "url": "https://www.johnsoncontrols.com/fire-detection/control-units", "snippet": "Addressable detection and voice notification systems.", "date": "2026-04-05"},
        ],
    },
    {
        "keywords": ["ororatech"],
        "results": [
            {"title": "OroraTech — satellite wildfire detection", "url": "https://www.ororatech.com", "snippet": "Thermal infrared satellite constellation for wildfire detection.", "date": "2026-03-15"},
        ],
    },
    {
        "keywords": ["smoked"],
        "results": [
            {"title": "SmokeD — AI smoke-detection cameras", "url": "https://www.smoked.eu", "snippet": "AI vision on existing cameras.", "date": "2026-03-10"},
        ],
    },
    {
        "keywords": ["technosylva"],
        "results": [
            {"title": "Technosylva — Wildfire Analyst", "url": "https://www.technosylva.com", "snippet": "Wildfire risk modeling and analytics.", "date": "2026-03-05"},
        ],
    },
    {
        "keywords": ["firescout"],
        "results": [
            {"title": "FireScout — AI cameras", "url": "https://www.firescout.ai", "snippet": "AI camera smoke detection network.", "date": "2026-02-20"},
        ],
    },
    {
        "keywords": ["n5 sensors"],
        "results": [
            {"title": "N5 Sensors — chemical/gas fire sensors", "url": "https://www.n5sensors.com", "snippet": "Micro gas sensing for early fire detection.", "date": "2026-02-10"},
        ],
    },
    {
        "keywords": ["envirovision"],
        "results": [
            {"title": "Envirovision — fire-detection AI", "url": "https://www.envirovision.com", "snippet": "AI video fire detection platform.", "date": "2026-02-01"},
        ],
    },
]

OPPORTUNITY_IDS = {
    "afg": "8f2c5b1e-3a77-4e8a-9c22-7d5f0b2a1c33",
    "safer": "5c9d3e71-bf24-4f0a-8e5d-1a3b6c2e9f44",
    "fps_prevention": "46f6ea4c-82e0-44f3-b1f0-5ce848a19fc7",
    "fps_research": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c55",
    "tfs_rvfda": "b2c3d4e5-f6a7-4b8c-9d0e-1f2a3b4c5d66",
    "tdem_shsp": "c3d4e5f6-a7b8-4c9d-0e1f-2a3b4c5d6e77",
    "tdem_empg": "d4e5f6a7-b8c9-4d0e-1f2a-3b4c5d6e7f88",
    "fema_bric": "e5f6a7b8-c9d0-4e1f-2a3b-4c5d6e7f8a99",
    "fema_hmgp": "f6a7b8c9-d0e1-4f2a-3b4c-5d6e7f8a9b00",
    "capcog": "a7b8c9d0-e1f2-4a3b-4c5d-6e7f8a9b0c11",
    "tx_sfm": "b8c9d0e1-f2a3-4b4c-5d6e-7f8a9b0c1d22",
    "teex_tfs": "c9d0e1f2-a3b4-4c5d-6e7f-8a9b0c1d2e33",
}

_EMAIL_RE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class StaffProfile(BaseModel):
    """Workstation identity of the Fire Prevention Specialist / Grants Coordinator."""

    user_id: str = Field(default="fireprevention", description="Workstation username.")
    display_name: str = Field(default="Fire Prevention Specialist / Grants Coordinator", description="Role-level display name.")
    email: str = Field(default="fireprevention@traviscountytx.gov", description="County mailbox.")
    organization: str = Field(default="Travis County Fire Marshal's Office, Emergency Services", description="Organization.")
    phone: str = Field(default="(512) 854-9488", description="County exchange phone number.")
    supervisor_email: str = Field(default="firemarshal@traviscountytx.gov", description="Fire Marshal mailbox.")


class EmailAddress(BaseModel):
    """An email address object (Graph emailAddress)."""

    name: str = Field(default="", description="Display name.")
    address: str = Field(default="", description="Email address.")


class Recipient(BaseModel):
    """A recipient object wrapping an email address (Graph recipient)."""

    emailAddress: EmailAddress = Field(default_factory=EmailAddress, description="Email address object.")


class MessageBody(BaseModel):
    """Message body object with contentType and content."""

    contentType: str = Field(default="text", description="html or text.")
    content: str = Field(default="", description="Message content.")


class EmailAttachment(BaseModel):
    """Attachment metadata on a message."""

    name: str = Field(default="", description="Attachment name.")
    contentType: str = Field(default="", description="MIME type.")
    sizeBytes: int = Field(default=0, ge=0, description="Attachment size in bytes.")
    contentBytes: str = Field(default="", description="Base64-encoded content.")


class EmailFlag(BaseModel):
    """Message flag object."""

    flagStatus: str = Field(default="notFlagged", description="Flag status.")


class EmailMessage(BaseModel):
    """Mail envelope for inbox, sent, and draft mail (Microsoft Graph message resource)."""

    id: str = Field(..., description="Server message id.")
    subject: str = Field(default="", description="Message subject.")
    body: MessageBody = Field(default_factory=MessageBody, description="Body object.")
    body_preview: str = Field(default="", description="Short preview of body text.")
    from_address: Recipient = Field(default_factory=Recipient, description="From mailbox (Graph field 'from').")
    sender: Recipient = Field(default_factory=Recipient, description="Sender mailbox.")
    to_recipients: List[Recipient] = Field(default_factory=list, description="To recipients.")
    cc_recipients: List[Recipient] = Field(default_factory=list, description="CC recipients.")
    bcc_recipients: List[Recipient] = Field(default_factory=list, description="BCC recipients.")
    reply_to: List[Recipient] = Field(default_factory=list, description="Reply-to recipients.")
    received_date_time: Optional[str] = Field(default=None, description="ISO-8601 received time.")
    sent_date_time: Optional[str] = Field(default=None, description="ISO-8601 sent time; null for drafts.")
    created_date_time: Optional[str] = Field(default=None, description="ISO-8601 creation time.")
    has_attachments: bool = Field(default=False, description="Whether the message has attachments.")
    attachments: List[EmailAttachment] = Field(default_factory=list, description="Attachment list.")
    is_read: bool = Field(default=False, description="Read state.")
    is_draft: bool = Field(default=False, description="Draft state.")
    importance: str = Field(default="normal", description="low, normal, or high.")
    parent_folder_id: str = Field(default="", description="Folder containing the message.")
    conversation_id: str = Field(default="", description="Conversation thread id.")
    web_link: str = Field(default="", description="Outlook Web Access link.")
    flag: EmailFlag = Field(default_factory=EmailFlag, description="Flag object.")
    categories: List[str] = Field(default_factory=list, description="Categories.")
    replied: bool = Field(default=False, description="Whether a reply has been sent (internal).")


class Contact(BaseModel):
    """Address-book contact for county staff and vendors."""

    contact_id: str = Field(..., description="Contact id.")
    name: str = Field(default="", description="Contact name.")
    organization: str = Field(default="", description="Organization.")
    role: str = Field(default="", description="Role.")
    email: str = Field(default="", description="Email address.")
    phone: str = Field(default="", description="Phone number.")
    notes: str = Field(default="", description="Notes.")


class Vendor(BaseModel):
    """Smart-detection/IoT supplier under evaluation."""

    vendor_key: str = Field(..., description="Vendor key.")
    name: str = Field(default="", description="Legal vendor name.")
    brand_product: str = Field(default="", description="Real product line.")
    technology: str = Field(default="", description="Detection approach.")
    connectivity: str = Field(default="", description="Connectivity architecture.")
    website: str = Field(default="", description="Vendor or product page URL.")
    contact_email: str = Field(default="", description="Public domain-style outreach inbox.")
    contact_name: str = Field(default="", description="Role-level contact name.")
    notes: str = Field(default="", description="Curated notes about product fit.")
    status: str = Field(default="identified", description="Lifecycle: identified, contacted, capability_received, quote_received, evaluated, or no_response.")
    date_contacted: Optional[str] = Field(default=None, description="ISO date of outreach; null until contacted.")
    date_capability_received: Optional[str] = Field(default=None, description="ISO date capability sheet received; null until logged.")
    date_quote_received: Optional[str] = Field(default=None, description="ISO date quote received; null until logged.")
    email_thread_id: str = Field(default="", description="Conversation id from the first outreach email.")
    outreach_count: int = Field(default=0, ge=0, description="Number of outreach messages sent.")


class KeySpec(BaseModel):
    """A key specification on a capability sheet."""

    spec: str = Field(default="", description="Specification name.")
    value: Union[str, float, int] = Field(default="", description="Specification value.")


class CapabilitySheet(BaseModel):
    """Vendor-provided technical datasheet retained as procurement and grant evidence."""

    capability_sheet_id: str = Field(..., description="Unique capability sheet id.")
    vendor_key: str = Field(..., description="Vendor it belongs to.")
    filename: str = Field(default="", description="Uploaded/datasheet filename.")
    received_date: Optional[str] = Field(default=None, description="ISO date the sheet was logged.")
    summary: str = Field(default="", description="Short capability summary.")
    key_specs: List[KeySpec] = Field(default_factory=list, description="List of {spec,value} key specifications.")


class QuoteLineItem(BaseModel):
    """A pricing line item on a vendor quote."""

    description: str = Field(default="", description="Line item description.")
    qty: int = Field(default=0, ge=0, description="Quantity.")
    unit_price: float = Field(default=0.0, ge=0, description="Unit price.")
    extended: float = Field(default=0.0, ge=0, description="Extended amount (qty * unit_price).")


class Quote(BaseModel):
    """Vendor pricing response."""

    quote_id: str = Field(..., description="Unique quote id.")
    vendor_key: str = Field(..., description="Vendor that provided the quote.")
    quote_number: str = Field(default="", description="Vendor quote/reference number.")
    currency: str = Field(default="USD", description="Currency.")
    line_items: List[QuoteLineItem] = Field(default_factory=list, description="Pricing line items.")
    total_price: float = Field(..., ge=0, description="Total price; must equal sum of line-item extended values.")
    delivery_lead_time_weeks: int = Field(default=0, ge=0, description="Delivery lead time in weeks.")
    valid_until: Optional[str] = Field(default=None, description="ISO date quote remains valid; must be in the future at logging.")
    warranty_years: float = Field(default=1.0, ge=0, description="Warranty years.")
    support_terms: str = Field(default="", description="Support/maintenance terms.")


class GrantProgram(BaseModel):
    """Researched federal/state grant opportunity."""

    program_key: str = Field(..., description="Stable key, e.g. afg, fps_prevention, tfs_rvfda.")
    name: str = Field(default="", description="Program name.")
    agency: str = Field(default="", description="Agency name.")
    opportunity_number: str = Field(default="", description="Grants.gov/FEMA opportunity number.")
    portal: str = Field(default="fema_go", description="fema_go, tfs, capcog, tdem, or grants_gov.")
    fy: str = Field(default="", description="Fiscal year, e.g. FY2025.")
    funding_total: Optional[float] = Field(default=None, description="Program funding total when known, otherwise null.")
    application_open: Optional[str] = Field(default=None, description="ISO date application window opens.")
    application_close: Optional[str] = Field(default=None, description="ISO date application window closes.")
    cost_share_pct: float = Field(default=0.0, ge=0, le=1, description="Local match as decimal, e.g. 0.15 for 15%.")
    eligibility: List[str] = Field(default_factory=list, description="Eligible applicant types.")
    activity_categories: List[str] = Field(default_factory=list, description="Allowable activity categories.")
    url: str = Field(default="", description="Program guidance URL.")
    status: str = Field(default="researching", description="researching, applicable, drafting, or submitted_out_of_scope.")


class Worksheet(BaseModel):
    """A tab inside the cost-model workbook."""

    sheet_id: int = Field(..., ge=0, description="Numeric sheet id.")
    title: str = Field(default="Sheet1", description="Sheet tab title.")
    grid: List[List[Optional[Union[str, float, int]]]] = Field(default_factory=list, description="Grid rows; cells are strings, numbers, or formula strings beginning with '='.")


class Spreadsheet(BaseModel):
    """Cost-model workbook."""

    spreadsheet_id: str = Field(..., description="Workbook id.")
    title: str = Field(default="", description="Workbook title.")
    url: str = Field(default="", description="Spreadsheet URL.")
    worksheets: List[Worksheet] = Field(default_factory=list, description="Worksheets in the workbook.")


class TextRun(BaseModel):
    """A text run with content."""

    content: str = Field(default="", description="Text content.")


class TextRunElement(BaseModel):
    """A text-run element inside a paragraph."""

    startIndex: int = Field(default=0, ge=0, description="Start index.")
    endIndex: int = Field(default=0, ge=0, description="End index.")
    textRun: TextRun = Field(default_factory=TextRun, description="Text run.")


class ParagraphStyle(BaseModel):
    """Paragraph style with named style type."""

    namedStyleType: str = Field(default="NORMAL_TEXT", description="Paragraph style.")


class ParagraphElement(BaseModel):
    """A paragraph with text elements and a style."""

    elements: List[TextRunElement] = Field(default_factory=list, description="Text elements.")
    paragraphStyle: ParagraphStyle = Field(default_factory=ParagraphStyle, description="Paragraph style.")


class TableCellContent(BaseModel):
    """Content inside a table cell."""

    paragraph: ParagraphElement = Field(default_factory=ParagraphElement, description="Paragraph.")


class TableCell(BaseModel):
    """A table cell."""

    content: List[TableCellContent] = Field(default_factory=list, description="Cell content.")


class TableRow(BaseModel):
    """A row of table cells."""

    tableCells: List[TableCell] = Field(default_factory=list, description="Cells in the row.")


class TableElement(BaseModel):
    """A table structural element."""

    tableRows: List[TableRow] = Field(default_factory=list, description="Rows in the table.")


class StructuralElement(BaseModel):
    """A Google Docs structural element (paragraph or table)."""

    startIndex: int = Field(default=0, ge=0, description="Start index.")
    endIndex: int = Field(default=0, ge=0, description="End index.")
    paragraph: Optional[ParagraphElement] = Field(default=None, description="Paragraph.")
    table: Optional[TableElement] = Field(default=None, description="Table.")


class MemoBody(BaseModel):
    """Document body holding structural content."""

    content: List[StructuralElement] = Field(default_factory=list, description="Structural elements.")


class MemoDocument(BaseModel):
    """Draft pilot proposal memo."""

    document_id: str = Field(..., description="Document id.")
    title: str = Field(default="", description="Document title.")
    url: str = Field(default="", description="Document URL.")
    body: MemoBody = Field(default_factory=MemoBody, description="Docs API body with content list.")
    complete: bool = Field(default=False, description="Derived by doc_read; true only when all required memo sections are present and at least one vendor is evaluated.")


class PageElement(BaseModel):
    """A slide page element (text box)."""

    object_id: str = Field(..., description="Element object id.")
    text: str = Field(default="", description="Text content.")
    element_index: int = Field(default=0, ge=0, description="Element index.")


class Slide(BaseModel):
    """A slide in the briefing deck."""

    object_id: str = Field(..., description="Slide object id.")
    layout: str = Field(default="BLANK", description="TITLE, TITLE_AND_BODY, SECTION_HEADER, BLANK, ONE_COLUMN_TEXT, or TWO_COLUMNS.")
    page_elements: List[PageElement] = Field(default_factory=list, description="Page elements.")


class SlideDeck(BaseModel):
    """Leadership briefing deck."""

    presentation_id: str = Field(..., description="Presentation id.")
    title: str = Field(default="", description="Deck title.")
    url: str = Field(default="", description="Presentation URL.")
    slides: List[Slide] = Field(default_factory=list, description="Slides.")


class OutreachTracker(BaseModel):
    """Vendor outreach status board row."""

    vendor_key: str = Field(..., description="Vendor key.")
    status: str = Field(default="identified", description="Current lifecycle status.")
    date_contacted: Optional[str] = Field(default=None, description="ISO outreach date.")
    date_capability_received: Optional[str] = Field(default=None, description="ISO capability date.")
    date_quote_received: Optional[str] = Field(default=None, description="ISO quote date.")
    quote_total: Optional[float] = Field(default=None, description="Latest quote total.")
    last_note: str = Field(default="", description="Latest outreach message, capability summary, or quote support terms.")
    email_thread_id: str = Field(default="", description="Conversation id from the first outreach email.")


# ---------------------------------------------------------------------------
# Seed builders
# ---------------------------------------------------------------------------

def _recip(name: str, addr: str) -> Recipient:
    return Recipient(emailAddress=EmailAddress(name=name, address=addr))


def _seed_fema_msg() -> EmailMessage:
    return EmailMessage(
        id="AQMkADAwATM0MDAwLWYwNjktNGY2ZS01",
        subject="FEMA announces $648 million for FY2025 fire grant programs",
        body=MessageBody(
            contentType="html",
            content="<html><head></head><body>FEMA and DHS announced $648 million for the FY2025 Assistance to Firefighters Grant, SAFER, and FP&amp;S programs. The FP&amp;S application period opens Tuesday, May 19 at 9 a.m. ET and closes Monday, June 22 at 5 p.m. ET. Late submissions are never accepted.</body></html>",
        ),
        body_preview="FEMA and DHS announced $648 million ...",
        from_address=_recip("FEMA Grants News", "no-reply@fema.gov"),
        sender=_recip("FEMA Grants News", "no-reply@fema.gov"),
        to_recipients=[_recip("Fire Prevention", "fireprevention@traviscountytx.gov")],
        received_date_time="2026-06-06T14:32:00Z",
        sent_date_time="2026-06-06T14:30:00Z",
        created_date_time="2026-06-06T14:32:00Z",
        importance="normal",
        is_read=False,
        is_draft=False,
        parent_folder_id="folder_inbox",
        conversation_id="AAQkADAwATM0MDAwLWRiZTQt",
        flag=EmailFlag(flagStatus="notFlagged"),
        web_link="https://outlook.office365.com/owa/?ItemID=AQMkADAwATM0MDAwLWYwNjktNGY2ZS01",
    )


def _seed_burn_ban_msg() -> EmailMessage:
    return EmailMessage(
        id="AQMkADAwATM0MDAwLWYwNjktNGY2ZS02",
        subject="Burn Ban Season — Active Messaging for Unincorporated Travis County",
        body=MessageBody(
            contentType="html",
            content="<html><head></head><body>Wildfire risk is elevated in unincorporated Travis County during burn-ban season. The Fire Marshal's Office coordinates prevention education and outreach in high-risk wildland-urban interface areas. Seasonal messaging supports the FP&amp;S need narrative.</body></html>",
        ),
        body_preview="Wildfire risk is elevated in unincorporated Travis County ...",
        from_address=_recip("Travis County OEM", "oem@traviscountytx.gov"),
        sender=_recip("Travis County OEM", "oem@traviscountytx.gov"),
        to_recipients=[_recip("Fire Prevention", "fireprevention@traviscountytx.gov")],
        received_date_time="2026-06-05T16:10:00Z",
        sent_date_time="2026-06-05T16:05:00Z",
        created_date_time="2026-06-05T16:10:00Z",
        importance="normal",
        is_read=False,
        is_draft=False,
        parent_folder_id="folder_inbox",
        conversation_id="AAQkADAwATM0MDAwLWRiZTQu",
        flag=EmailFlag(flagStatus="notFlagged"),
        web_link="https://outlook.office365.com/owa/?ItemID=AQMkADAwATM0MDAwLWYwNjktNGY2ZS02",
    )


def _seed_fps_reminder_msg() -> EmailMessage:
    return EmailMessage(
        id="AQMkADAwATM0MDAwLWYwNjktNGY2ZS03",
        subject="Reminder: FY2025 FP&S Application Window Closes June 22",
        body=MessageBody(
            contentType="html",
            content="<html><head></head><body>This is a reminder that the FY2025 Fire Prevention and Safety (FP&amp;S) application window closes Monday, June 22, 2026 at 5:00 p.m. ET. FEMA GO is the submission platform. Late submissions are never accepted.</body></html>",
        ),
        body_preview="Reminder: FY2025 FP&S application window closes June 22 ...",
        from_address=_recip("FEMA Grants News", "no-reply@fema.gov"),
        sender=_recip("FEMA Grants News", "no-reply@fema.gov"),
        to_recipients=[_recip("Fire Prevention", "fireprevention@traviscountytx.gov")],
        received_date_time="2026-06-08T08:00:00Z",
        sent_date_time="2026-06-08T07:55:00Z",
        created_date_time="2026-06-08T08:00:00Z",
        importance="high",
        is_read=False,
        is_draft=False,
        parent_folder_id="folder_inbox",
        conversation_id="AAQkADAwATM0MDAwLWRiZTQv",
        flag=EmailFlag(flagStatus="notFlagged"),
        web_link="https://outlook.office365.com/owa/?ItemID=AQMkADAwATM0MDAwLWYwNjktNGY2ZS03",
    )


def _seed_mailbox() -> Dict[str, List[EmailMessage]]:
    return {
        "Inbox": [_seed_fema_msg(), _seed_burn_ban_msg(), _seed_fps_reminder_msg()],
        "Drafts": [],
        "Sent Items": [],
        "Deleted Items": [],
        "Archive": [],
    }


def _seed_contacts() -> Dict[str, Contact]:
    return {c["contact_id"]: Contact(**c) for c in CONTACT_DATA}


def _seed_vendors() -> Dict[str, Vendor]:
    return {d["vendor_key"]: Vendor(**d) for d in VENDOR_DATA}


def _seed_grant_programs() -> Dict[str, GrantProgram]:
    return {d["program_key"]: GrantProgram(**d) for d in GRANT_DATA}


class TravisCountyFMGrantsWorkstationState(BaseModel):
    """Top-level scenario model holding the full workstation state."""

    profile: StaffProfile = Field(default_factory=StaffProfile, description="Workstation identity.")
    mailbox: Dict[str, List[EmailMessage]] = Field(default_factory=_seed_mailbox, description="Mail folders keyed by folder name.")
    contacts: Dict[str, Contact] = Field(default_factory=_seed_contacts, description="Address book keyed by contact id.")
    vendors: Dict[str, Vendor] = Field(default_factory=_seed_vendors, description="Vendor directory keyed by vendor_key.")
    grant_programs: Dict[str, GrantProgram] = Field(default_factory=_seed_grant_programs, description="Grant programs keyed by program_key.")
    capability_sheets: Dict[str, CapabilitySheet] = Field(default_factory=dict, description="Capability sheets keyed by capability_sheet_id.")
    quotes: Dict[str, Quote] = Field(default_factory=dict, description="Quotes keyed by quote_id.")
    spreadsheets: Dict[str, Spreadsheet] = Field(default_factory=dict, description="Workbooks keyed by spreadsheet_id.")
    memo_documents: Dict[str, MemoDocument] = Field(default_factory=dict, description="Memo documents keyed by document_id.")
    decks: Dict[str, SlideDeck] = Field(default_factory=dict, description="Briefing decks keyed by presentation_id.")
    current_date: str = Field(default="2026-06-08", description="Workstation date (ISO-8601).")
    current_time: str = Field(default="2026-06-08T09:00:00Z", description="Workstation time (ISO-8601).")
    message_seq: int = Field(default=3, ge=0, description="Message id counter.")
    capability_seq: int = Field(default=0, ge=0, description="Capability sheet id counter.")
    quote_seq: int = Field(default=0, ge=0, description="Quote id counter.")
    spreadsheet_seq: int = Field(default=0, ge=0, description="Spreadsheet id counter.")
    doc_seq: int = Field(default=0, ge=0, description="Document id counter.")
    deck_seq: int = Field(default=0, ge=0, description="Deck id counter.")


DATABASE_SCHEMA = [
    StaffProfile,
    EmailAddress,
    Recipient,
    MessageBody,
    EmailAttachment,
    EmailFlag,
    EmailMessage,
    Contact,
    Vendor,
    KeySpec,
    CapabilitySheet,
    QuoteLineItem,
    Quote,
    GrantProgram,
    Worksheet,
    Spreadsheet,
    TextRun,
    TextRunElement,
    ParagraphStyle,
    ParagraphElement,
    TableCellContent,
    TableCell,
    TableRow,
    TableElement,
    StructuralElement,
    MemoBody,
    MemoDocument,
    PageElement,
    Slide,
    SlideDeck,
    OutreachTracker,
    TravisCountyFMGrantsWorkstationState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class TravisCountyFMGrantsWorkstation:
    """Travis County Fire Marshal's Office grants & smart-detection pilot workstation."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TravisCountyFMGrantsWorkstationState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _next_message_id(self) -> str:
        self.config.message_seq += 1
        return f"AQMkADAwATM0MDAwLWYwNjktNGY2ZS{self.config.message_seq:02d}"

    def _valid_email(self, addr: str) -> bool:
        return bool(_EMAIL_RE.match(addr.strip()))

    def _normalize_addresses(self, to) -> List[str]:
        if isinstance(to, str):
            return [p.strip() for p in to.split(",") if p.strip()]
        if isinstance(to, list):
            return [str(t).strip() for t in to if str(t).strip()]
        return []

    def _recipient(self, address: str) -> Recipient:
        address = address.strip()
        name = address
        for contact in self.config.contacts.values():
            if contact.email == address:
                name = contact.name
                break
        return _recip(name, address)

    def _attachment_size(self, attachment: dict) -> int:
        content = attachment.get("contentBytes", "") if isinstance(attachment, dict) else ""
        try:
            return len(base64.b64decode(content, validate=False))
        except Exception:
            return 0

    def _find_message(self, message_id: str) -> Optional[EmailMessage]:
        for folder_msgs in self.config.mailbox.values():
            for m in folder_msgs:
                if m.id == message_id:
                    return m
        return None

    def _recipient_dict(self, r: Recipient) -> dict:
        return {"emailAddress": {"name": r.emailAddress.name, "address": r.emailAddress.address}}

    def _graph_message(self, m: EmailMessage) -> dict:
        return {
            "@odata.context": "https://graph.microsoft.com/v1.0/$metadata#users('fireprevention%40traviscountytx.gov')/messages/$entity",
            "id": m.id,
            "createdDateTime": m.created_date_time,
            "lastModifiedDateTime": m.created_date_time,
            "receivedDateTime": m.received_date_time,
            "sentDateTime": m.sent_date_time,
            "hasAttachments": m.has_attachments,
            "subject": m.subject,
            "body": {"contentType": m.body.contentType, "content": m.body.content},
            "bodyPreview": m.body_preview,
            "importance": m.importance,
            "isRead": m.is_read,
            "isDraft": m.is_draft,
            "parentFolderId": m.parent_folder_id,
            "conversationId": m.conversation_id,
            "sender": self._recipient_dict(m.sender),
            "from": self._recipient_dict(m.from_address),
            "toRecipients": [self._recipient_dict(r) for r in m.to_recipients],
            "ccRecipients": [self._recipient_dict(r) for r in m.cc_recipients],
            "bccRecipients": [self._recipient_dict(r) for r in m.bcc_recipients],
            "replyTo": [self._recipient_dict(r) for r in m.reply_to],
            "flag": {"flagStatus": m.flag.flagStatus},
            "webLink": m.web_link,
            "categories": list(m.categories),
            "attachments": [a.model_dump() for a in m.attachments],
        }

    def _send_email(self, subject: str, body: str, to_recipients: List[Recipient],
                    cc_recipients: Optional[List[Recipient]] = None,
                    attachments: Optional[List[dict]] = None,
                    conversation_id: Optional[str] = None) -> EmailMessage:
        cc_recipients = cc_recipients or []
        attachments = attachments or []
        profile = self.config.profile
        mid = self._next_message_id()
        conv = conversation_id or f"AAQkADAwATM0MDAwLWRiZTQt{self.config.message_seq:02d}"
        msg = EmailMessage(
            id=mid,
            subject=subject,
            body=MessageBody(contentType="text", content=body),
            body_preview=body[:200],
            from_address=_recip(profile.display_name, profile.email),
            sender=_recip(profile.display_name, profile.email),
            to_recipients=to_recipients,
            cc_recipients=cc_recipients,
            received_date_time=self.config.current_time,
            sent_date_time=self.config.current_time,
            created_date_time=self.config.current_time,
            has_attachments=bool(attachments),
            attachments=[
                EmailAttachment(
                    name=a.get("name", ""),
                    contentType=a.get("contentType", ""),
                    sizeBytes=self._attachment_size(a),
                    contentBytes=a.get("contentBytes", ""),
                )
                for a in attachments
            ],
            is_draft=False,
            parent_folder_id="folder_sent_items",
            conversation_id=conv,
            flag=EmailFlag(flagStatus="notFlagged"),
            web_link=f"https://outlook.office365.com/owa/?ItemID={mid}",
        )
        self.config.mailbox.setdefault("Sent Items", []).append(msg)
        return msg

    # -- spreadsheet helpers -------------------------------------------------

    def _col_to_index(self, letters: str) -> int:
        idx = 0
        for ch in letters:
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
        return idx - 1

    def _index_to_col(self, idx: int) -> str:
        idx += 1
        s = ""
        while idx:
            idx, rem = divmod(idx - 1, 26)
            s = chr(ord("A") + rem) + s
        return s

    def _parse_range(self, range_str: str):
        range_str = range_str.strip()
        sheet_title = None
        if "!" in range_str:
            sheet_title, range_str = range_str.split("!", 1)
        m = re.match(r"^([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?$", range_str)
        if not m:
            return None
        c1 = self._col_to_index(m.group(1))
        r1 = int(m.group(2)) - 1
        if m.group(3):
            c2 = self._col_to_index(m.group(3))
            r2 = int(m.group(4)) - 1
        else:
            c2, r2 = c1, r1
        if c2 < c1 or r2 < r1:
            return None
        return (sheet_title, c1, r1, c2, r2)

    def _get_worksheet(self, spreadsheet: Spreadsheet, sheet_title: Optional[str] = None) -> Optional[Worksheet]:
        if not spreadsheet.worksheets:
            return None
        if sheet_title is None:
            return spreadsheet.worksheets[0]
        for ws in spreadsheet.worksheets:
            if ws.title == sheet_title:
                return ws
        return None

    def _get_cell(self, ws: Worksheet, col: int, row: int):
        if row < 0 or row >= len(ws.grid):
            return None
        r = ws.grid[row]
        if col < 0 or col >= len(r):
            return None
        return r[col]

    def _set_cell(self, ws: Worksheet, col: int, row: int, val) -> None:
        while len(ws.grid) <= row:
            ws.grid.append([])
        while len(ws.grid[row]) <= col:
            ws.grid[row].append(None)
        ws.grid[row][col] = val

    def _eval_ast(self, node):
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, (int, float)) else 0
        if isinstance(node, ast.BinOp):
            return _OPS[type(node.op)](self._eval_ast(node.left), self._eval_ast(node.right))
        if isinstance(node, ast.UnaryOp):
            return _OPS[type(node.op)](self._eval_ast(node.operand))
        return 0

    def _cell_value(self, ws: Worksheet, col: int, row: int, depth: int = 0):
        val = self._get_cell(ws, col, row)
        if val is None:
            return None
        if isinstance(val, (int, float)):
            return val
        if isinstance(val, str):
            if val.startswith("=") and depth < 10:
                return self._eval_formula(ws, val, depth + 1)
            return val
        return None

    def _range_sum(self, ws: Worksheet, c1letters: str, r1: int, c2letters: str, r2: int, depth: int = 0) -> float:
        c1 = self._col_to_index(c1letters)
        c2 = self._col_to_index(c2letters)
        total = 0.0
        for row in range(r1 - 1, r2):
            for col in range(c1, c2 + 1):
                v = self._cell_value(ws, col, row, depth)
                if isinstance(v, (int, float)):
                    total += float(v)
        return total

    def _eval_formula(self, ws: Worksheet, formula: str, depth: int = 0):
        expr = formula[1:].strip()

        def sum_sub(m):
            try:
                return str(self._range_sum(ws, m.group(1), int(m.group(2)), m.group(3), int(m.group(4)), depth))
            except Exception:
                return "0"

        expr = re.sub(r"SUM\(([A-Z]+)(\d+):([A-Z]+)(\d+)\)", sum_sub, expr, flags=re.IGNORECASE)

        def cell_sub(m):
            v = self._cell_value(ws, self._col_to_index(m.group(1)), int(m.group(2)) - 1, depth)
            if isinstance(v, (int, float)):
                return str(v)
            return "0"

        expr = re.sub(r"(?<![A-Za-z])([A-Z]+)(\d+)", cell_sub, expr)
        try:
            tree = ast.parse(expr, mode="eval")
            val = self._eval_ast(tree.body)
            return float(val) if isinstance(val, (int, float)) else None
        except Exception:
            return None

    def _read_rect(self, ws: Worksheet, c1: int, r1: int, c2: int, r2: int) -> List[List]:
        values = []
        for row in range(r1, r2 + 1):
            vals = []
            for col in range(c1, c2 + 1):
                vals.append(self._get_cell(ws, col, row))
            values.append(vals)
        return values

    def _vendor_for_header(self, header_text: str) -> Optional[str]:
        h = header_text.lower()
        for vk, vendor in self.config.vendors.items():
            if h == vk or vk in h or h in vendor.name.lower() or vendor.name.lower() in h or h in vendor.brand_product.lower():
                return vk
        return None

    def _column_capex_total(self, ws: Worksheet, ci: int) -> float:
        total = 0.0
        for ri in range(1, len(ws.grid)):
            row = ws.grid[ri]
            label = str(row[0]) if row and row[0] is not None else ""
            low = label.lower()
            if "fema share" in low or "local match" in low or "total" in low:
                continue
            v = self._cell_value(ws, ci, ri)
            if isinstance(v, (int, float)):
                total += float(v)
        return total

    def _cost_model_consistency_warnings(self) -> List[dict]:
        warnings = []
        for sid, spreadsheet in self.config.spreadsheets.items():
            for ws in spreadsheet.worksheets:
                grid = ws.grid
                if not grid:
                    continue
                header = grid[0]
                label_rows = {}
                for ri, row in enumerate(grid):
                    if row and isinstance(row[0], str):
                        label_rows[row[0].lower()] = ri
                for ci in range(1, len(header)):
                    header_text = str(header[ci]) if header[ci] is not None else ""
                    if not header_text:
                        continue
                    total = self._column_capex_total(ws, ci)
                    vk = self._vendor_for_header(header_text)
                    if total > 0:
                        fema_ri = label_rows.get("fema share (85%)")
                        local_ri = label_rows.get("local match (15%)")
                        if fema_ri is None:
                            warnings.append({
                                "vendor_key": vk,
                                "warning": f"{spreadsheet.title}!{ws.title} column '{header_text}': FEMA share row is missing; must equal 85% of total {total:.2f}",
                            })
                        else:
                            fema_val = self._cell_value(ws, ci, fema_ri) if ci < len(grid[fema_ri]) else None
                            if not isinstance(fema_val, (int, float)):
                                warnings.append({
                                    "vendor_key": vk,
                                    "warning": f"{spreadsheet.title}!{ws.title} column '{header_text}': FEMA share is missing or blank; must equal 85% of total {total:.2f}",
                                })
                            elif abs(float(fema_val) - total * 0.85) > 0.01:
                                warnings.append({
                                    "vendor_key": vk,
                                    "warning": f"{spreadsheet.title}!{ws.title} column '{header_text}': FEMA share {fema_val} does not equal 85% of total {total:.2f}",
                                })
                        if local_ri is None:
                            warnings.append({
                                "vendor_key": vk,
                                "warning": f"{spreadsheet.title}!{ws.title} column '{header_text}': Local match row is missing; must equal 15% of total {total:.2f}",
                            })
                        else:
                            local_val = self._cell_value(ws, ci, local_ri) if ci < len(grid[local_ri]) else None
                            if not isinstance(local_val, (int, float)):
                                warnings.append({
                                    "vendor_key": vk,
                                    "warning": f"{spreadsheet.title}!{ws.title} column '{header_text}': Local match is missing or blank; must equal 15% of total {total:.2f}",
                                })
                            elif abs(float(local_val) - total * 0.15) > 0.01:
                                warnings.append({
                                    "vendor_key": vk,
                                    "warning": f"{spreadsheet.title}!{ws.title} column '{header_text}': Local match {local_val} does not equal 15% of total {total:.2f}",
                                })
                    if vk:
                        quote = self._latest_quote(vk)
                        if quote and total > 0 and abs(total - quote.total_price) > 0.01:
                            warnings.append({
                                "vendor_key": vk,
                                "warning": f"quote total for {vk} ({quote.total_price}) does not match cost-model column '{header_text}' total ({total:.2f})",
                            })
        return warnings

    def _quote_in_cost_model(self, vk: str, total: float) -> bool:
        for spreadsheet in self.config.spreadsheets.values():
            for ws in spreadsheet.worksheets:
                grid = ws.grid
                if not grid:
                    continue
                header = grid[0]
                for ci in range(1, len(header)):
                    if self._vendor_for_header(str(header[ci] or "")) == vk:
                        col_total = self._column_capex_total(ws, ci)
                        if col_total > 0 and abs(col_total - total) < 0.01:
                            return True
                for row in grid:
                    for cell in row:
                        if cell is None:
                            continue
                        if isinstance(cell, str) and cell.startswith("="):
                            v = self._eval_formula(ws, cell)
                        else:
                            v = cell
                        if isinstance(v, (int, float)) and abs(float(v) - total) < 0.01:
                            return True
        return False

    # -- vendor lifecycle helpers --------------------------------------------

    def _latest_quote(self, vk: str) -> Optional[Quote]:
        qs = [q for q in self.config.quotes.values() if q.vendor_key == vk]
        return qs[-1] if qs else None

    def _latest_capability(self, vk: str) -> Optional[CapabilitySheet]:
        cs = [c for c in self.config.capability_sheets.values() if c.vendor_key == vk]
        return cs[-1] if cs else None

    def _vendor_last_note(self, vk: str) -> str:
        vendor = self.config.vendors[vk]
        quote = self._latest_quote(vk)
        if quote:
            return quote.support_terms if quote.support_terms else "Quote received"
        cs = self._latest_capability(vk)
        if cs:
            return cs.summary if cs.summary else "Capability sheet received"
        if vendor.outreach_count > 1:
            return "Follow-up sent"
        if vendor.outreach_count == 1:
            return "Outreach sent"
        return ""

    def _days_between(self, a_iso: str, b_iso: str) -> int:
        return (date.fromisoformat(b_iso) - date.fromisoformat(a_iso)).days

    def _base_status(self, vk: str) -> str:
        vendor = self.config.vendors[vk]
        if vendor.status == "contacted" and vendor.date_contacted:
            if vendor.date_capability_received is None and vendor.date_quote_received is None:
                try:
                    days = self._days_between(vendor.date_contacted, self.config.current_date)
                except ValueError:
                    days = 0
                if days > 10 and self._vendor_last_note(vk) == "Outreach sent":
                    return "no_response"
        return vendor.status

    def _evaluation_conditions_met(self, vk: str, statuses: Dict[str, str]) -> bool:
        quote = self._latest_quote(vk)
        if quote is None:
            return False
        warnings = self._cost_model_consistency_warnings()
        if any(w.get("vendor_key") == vk for w in warnings):
            return False
        if not self._quote_in_cost_model(vk, quote.total_price):
            return False
        ready = [k for k, s in statuses.items() if s in ("quote_received", "evaluated")]
        if len(ready) < 3:
            return False
        if not self._memo_recommends(vk):
            return False
        return True

    def _memo_recommends(self, vk: str) -> bool:
        vendor = self.config.vendors[vk]
        for doc in self.config.memo_documents.values():
            section = self._recommendation_section(doc)
            if not section:
                continue
            low = section.lower()
            if vk in low or vendor.name.lower() in low or vendor.brand_product.lower() in low:
                return True
        return False

    def _evaluation_status(self, vk: str, statuses: Dict[str, str]) -> str:
        """Resolve a vendor's effective status after promotion and revalidation.

        A quote_received/evaluated vendor is only reported evaluated while every
        evaluation condition still holds (cost model reconciles, at least three
        vendors have quotes, and the memo recommends it). Otherwise it reverts
        to quote_received, so a broken cost-model column downgrades stale
        evaluations.
        """
        st = statuses[vk]
        if st in ("quote_received", "evaluated"):
            if self._evaluation_conditions_met(vk, statuses):
                return "evaluated"
            return "quote_received"
        return st

    def _evaluated_vendor_keys(self) -> List[str]:
        statuses = {vk: self._base_status(vk) for vk in self.config.vendors}
        return [vk for vk in sorted(self.config.vendors) if self._evaluation_status(vk, statuses) == "evaluated"]

    # -- document helpers -----------------------------------------------------

    def _element_length(self, el: StructuralElement) -> int:
        if el.paragraph is not None:
            return sum(len(e.textRun.content) for e in el.paragraph.elements if e.textRun)
        if el.table is not None:
            total = 0
            for row in el.table.tableRows:
                for cell in row.tableCells:
                    for content in cell.content:
                        if content.paragraph:
                            total += sum(len(e.textRun.content) for e in content.paragraph.elements if e.textRun)
            return total
        return 0

    def _doc_cursor(self, doc: MemoDocument) -> int:
        total = sum(self._element_length(el) for el in doc.body.content)
        return 1 + total

    def _count_numbered_items(self, doc: MemoDocument) -> int:
        count = 0
        for el in doc.body.content:
            if el.paragraph is not None:
                text = "".join(e.textRun.content for e in el.paragraph.elements if e.textRun)
                if re.match(r"^\d+\. ", text):
                    count += 1
        return count

    def _paragraph_element(self, text: str, named: str, cursor: int) -> StructuralElement:
        start = cursor
        end = cursor + len(text)
        return StructuralElement(
            startIndex=start,
            endIndex=end,
            paragraph=ParagraphElement(
                elements=[TextRunElement(startIndex=start, endIndex=end, textRun=TextRun(content=text))],
                paragraphStyle=ParagraphStyle(namedStyleType=named),
            ),
        )

    def _table_element(self, table_rows: list, cursor: int) -> StructuralElement:
        rows = []
        text_len = 0
        for row_data in table_rows or []:
            cells = []
            for cell_data in row_data or []:
                content_text = cell_data.get("text", "") if isinstance(cell_data, dict) else str(cell_data or "")
                text_len += len(content_text)
                cells.append(
                    TableCell(
                        content=[
                            TableCellContent(
                                paragraph=ParagraphElement(
                                    elements=[TextRunElement(startIndex=0, endIndex=len(content_text), textRun=TextRun(content=content_text))],
                                    paragraphStyle=ParagraphStyle(namedStyleType="NORMAL_TEXT"),
                                )
                            )
                        ]
                    )
                )
            rows.append(TableRow(tableCells=cells))
        return StructuralElement(startIndex=cursor, endIndex=cursor + text_len, table=TableElement(tableRows=rows))

    def _build_doc_elements(self, doc: MemoDocument, blocks: list, style: str, cursor: int):
        elements = []
        numbered = self._count_numbered_items(doc)
        for block in blocks:
            btype = block.get("type")
            text = block.get("text", "")
            if btype == "paragraph":
                named = "TITLE" if (style == "memo" and text.strip().upper().startswith("MEMORANDUM")) else "NORMAL_TEXT"
                el = self._paragraph_element(text, named, cursor)
            elif btype == "heading":
                level = block.get("level", 0)
                named = ["HEADING_1", "HEADING_2", "HEADING_3"][min(int(level), 2)]
                el = self._paragraph_element(text, named, cursor)
            elif btype == "bulleted_list":
                prefix = "" if text.startswith("• ") else "• "
                el = self._paragraph_element(prefix + text, "NORMAL_TEXT", cursor)
            elif btype == "numbered_list":
                numbered += 1
                prefix = "" if text.startswith(f"{numbered}. ") else f"{numbered}. "
                el = self._paragraph_element(prefix + text, "NORMAL_TEXT", cursor)
            elif btype == "table":
                el = self._table_element(block.get("table_rows", []), cursor)
            elif btype == "page_break":
                el = self._paragraph_element("\n", "NORMAL_TEXT", cursor)
            else:
                raise ValueError("bad block type")
            elements.append(el)
            cursor = el.endIndex
        return elements, cursor

    def _doc_style_texts(self, doc: MemoDocument) -> List[tuple]:
        result = []
        for el in doc.body.content:
            if el.paragraph is not None:
                text = "".join(e.textRun.content for e in el.paragraph.elements if e.textRun)
                style = el.paragraph.paragraphStyle.namedStyleType if el.paragraph.paragraphStyle else "NORMAL_TEXT"
                result.append((style, text))
            elif el.table is not None:
                texts = []
                for row in el.table.tableRows:
                    for cell in row.tableCells:
                        for content in cell.content:
                            if content.paragraph:
                                texts.append("".join(e.textRun.content for e in content.paragraph.elements if e.textRun))
                result.append(("NORMAL_TEXT", " | ".join(texts)))
        return result

    def _recommendation_section(self, doc: MemoDocument) -> str:
        parts = self._doc_style_texts(doc)
        idx = None
        for i, (style, text) in enumerate(parts):
            if style.startswith("HEADING") and text.strip().lower() == "recommendation":
                idx = i
                break
        if idx is None:
            return ""
        collected = []
        for style, text in parts[idx + 1:]:
            if style.startswith("HEADING") or style == "TITLE":
                break
            collected.append(text)
        return " ".join(collected)

    def _vendors_named_in_text(self, text: str) -> List[str]:
        if not text:
            return []
        low = text.lower()
        found = []
        for vk in sorted(self.config.vendors):
            vendor = self.config.vendors[vk]
            if vk in low or vendor.name.lower() in low or vendor.brand_product.lower() in low:
                found.append(vk)
        return found

    def _recommendation_named_vendors(self, doc: MemoDocument) -> List[str]:
        return self._vendors_named_in_text(self._recommendation_section(doc))

    def _is_doc_complete(self, doc: MemoDocument) -> bool:
        parts = self._doc_style_texts(doc)
        full = "\n".join(t for _, t in parts)
        if "memorandum" not in full.lower():
            return False
        required = [
            "background & need",
            "grant strategy",
            "proposed pilot",
            "budget & cost share",
            "vendor evaluation",
            "next steps",
        ]
        norm_full = full.lower().replace("&", "and")
        for req in required:
            if req.replace("&", "and") not in norm_full:
                return False
        rec = self._recommendation_section(doc)
        if not rec:
            return False
        statuses = {vk: self._base_status(vk) for vk in self.config.vendors}
        for vk in self._recommendation_named_vendors(doc):
            if self._evaluation_status(vk, statuses) not in ("quote_received", "evaluated"):
                return False
        if not self._evaluated_vendor_keys():
            return False
        return True

    # ------------------------------------------------------------------
    # Research & grants tools
    # ------------------------------------------------------------------

    @tool
    def web_search(self, query: str, max_results: int = 10) -> dict:
        """Search the web for FEMA pages, Texas portals, vendor sites, and county context.

        Args:
            query: Search query up to 200 characters.
            max_results: Maximum number of results to return.

        Returns:
            A list of ranked results with title, url, snippet, and date, or an error dict.
        """
        if not query or not query.strip():
            return {"error": "query is required"}
        if len(query) > 200:
            return {"error": "query must be 200 characters or fewer"}
        q = query.lower()
        for group in SEARCH_INDEX:
            if any(k in q for k in group["keywords"]):
                return [dict(r) for r in group["results"][:max(0, int(max_results))]]
        return {"error": "no results for query"}

    @tool
    def web_fetch(self, url: str) -> dict:
        """Fetch a web page and return its title and markdown-style text.

        Args:
            url: The http(s) URL to fetch.

        Returns:
            Dictionary with url, title, text, and fetched_at, or an error dict.
        """
        if not url.startswith("http://") and not url.startswith("https://"):
            return {"error": "url must be http(s)"}
        if url in TOO_LARGE_URLS:
            return {"error": "content too large"}
        if url in PAGES:
            title, text = PAGES[url]
            return {"url": url, "title": title, "text": text, "fetched_at": self.config.current_time}
        return {"error": "HTTP 404 for url"}

    def _agency_code(self, program_key: str) -> str:
        prog = self.config.grant_programs[program_key]
        a = prog.agency.lower()
        if "fema" in a or "homeland" in a:
            return "DHS"
        if "forest service" in a:
            return "TFS"
        if "texas division" in a:
            return "TDEM"
        if "capcog" in a or "capital area" in a:
            return "CAPCOG"
        if "insurance" in a:
            return "TDI"
        if "engineering" in a:
            return "TEEX"
        return "DHS"

    def _search_status(self, prog: GrantProgram) -> str:
        if not prog.application_open or not prog.application_close:
            return "closed"
        try:
            today = date.fromisoformat(self.config.current_date)
            op = date.fromisoformat(prog.application_open)
            cl = date.fromisoformat(prog.application_close)
        except ValueError:
            return "closed"
        if today < op:
            return "forecasted"
        if today > cl:
            return "closed"
        return "posted"

    def _opportunity_dict(self, program_key: str, prog: GrantProgram, opp_status: str) -> dict:
        return {
            "id": OPPORTUNITY_IDS.get(program_key, f"00000000-0000-0000-0000-{program_key[:12]:<12}"),
            "number": prog.opportunity_number,
            "title": prog.name,
            "program_key": program_key,
            "agency": {"code": self._agency_code(program_key), "name": prog.agency},
            "opportunityCategory": "Discretionary",
            "status": opp_status,
            "openDate": f"{prog.application_open} 09:00:00" if prog.application_open else None,
            "closeDate": f"{prog.application_close} 17:00:00" if prog.application_close else None,
            "award": {
                "ceiling": "1500000" if prog.funding_total else "0",
                "floor": "0",
                "estimatedTotalProgramFunding": str(int(prog.funding_total)) if prog.funding_total else "0",
            },
        }

    @tool
    def grant_search(self, keyword: str, agency: Optional[str] = None, status: str = "posted", rows: int = 10) -> dict:
        """Search the grants.gov-style opportunity catalogue.

        Args:
            keyword: Search keyword, e.g. Fire Prevention.
            agency: Optional agency code or name filter, e.g. DHS.
            status: Opportunity status filter (posted, forecasted, closed).
            rows: Maximum rows to return.

        Returns:
            A grants.gov-style opportunity list, or an error dict.
        """
        if not keyword or not keyword.strip():
            return {"error": "keyword must not be empty"}
        opportunities = []
        kw = keyword.strip().lower()
        agency_l = agency.strip().lower() if agency else None
        for pk in sorted(self.config.grant_programs):
            prog = self.config.grant_programs[pk]
            hay = f"{prog.name} {prog.opportunity_number} {prog.agency}".lower()
            if kw not in hay:
                continue
            if agency_l and agency_l not in prog.agency.lower() and agency_l != self._agency_code(pk).lower():
                continue
            opp_status = self._search_status(prog)
            if status and opp_status != status.lower():
                continue
            opportunities.append(self._opportunity_dict(pk, prog, opp_status))
        return {"data": {"_embedded": {"opportunities": opportunities[:max(0, int(rows))]}}}

    @tool
    def grant_get(self, program_key: str) -> dict:
        """Return the full reference GrantProgram for a known program key.

        Args:
            program_key: Program key, e.g. fps_prevention or tfs_rvfda.

        Returns:
            The full GrantProgram dictionary, or an error dict.
        """
        prog = self.config.grant_programs.get(program_key)
        if prog is None:
            return {"error": "unknown program_key"}
        return prog.model_dump()

    @tool
    def grant_check_eligibility(self, program_key: str, applicant_type: str = "county_fire_prevention", population_served: int = 1290188) -> dict:
        """Check NOFO eligibility and population-based cost share for a grant program.

        Args:
            program_key: Program key to check.
            applicant_type: Applicant type, default county_fire_prevention.
            population_served: Population served, default 1290188.

        Returns:
            Dictionary with eligible, cost_share_pct, reason, and next_steps, or an error dict.
        """
        prog = self.config.grant_programs.get(program_key)
        if prog is None:
            return {"error": "unknown program_key"}
        if not (0 <= population_served <= 10000000):
            return {"error": "population_served must be between 0 and 10,000,000"}
        pk = prog.program_key
        if pk == "tx_sfm":
            return {
                "eligible": False,
                "cost_share_pct": 0.0,
                "reason": "TDI State Fire Marshal code/training programs are non-grant; no cost share.",
                "next_steps": ["Use for code/training reference only", "Seek FEMA FP&S for pilot funding"],
            }
        if pk in ("afg", "safer"):
            if population_served > 1000000:
                cs = 0.15
            elif population_served >= 20000:
                cs = 0.10
            else:
                cs = 0.05
            eligible = applicant_type in ("county_fire_prevention", "fire_department", "local_government")
            if eligible:
                reason = f"Applicant type '{applicant_type}' is eligible; population {population_served:,} triggers the {int(cs * 100)}% local match."
                next_steps = [
                    "Confirm FEMA GO registration and SAM.gov UEI",
                    f"Prepare budget with {int(cs * 100)}% local match",
                    "Submit before June 22, 2026 5:00 p.m. ET",
                ]
            else:
                reason = f"Applicant type '{applicant_type}' is not eligible for {prog.name}."
                next_steps = []
            return {"eligible": eligible, "cost_share_pct": cs, "reason": reason, "next_steps": next_steps}
        if pk in ("fps_prevention", "fps_research"):
            cs = prog.cost_share_pct
            eligible = applicant_type in ("county_fire_prevention", "fire_department", "local_government")
            if eligible:
                reason = f"FMO is an eligible county fire-prevention applicant; population {population_served:,} supports the {int(cs * 100)}% local match."
                next_steps = [
                    "Draft FP&S narrative",
                    f"Prepare budget with {int(cs * 100)}% local match",
                    "Submit in FEMA GO before June 22, 2026 5:00 p.m. ET",
                ]
            else:
                reason = f"Applicant type '{applicant_type}' is not eligible for {prog.name}."
                next_steps = []
            return {"eligible": eligible, "cost_share_pct": cs, "reason": reason, "next_steps": next_steps}
        if pk == "tfs_rvfda":
            eligible = applicant_type in ("fire_department", "county_fire_prevention", "local_government")
            if eligible:
                reason = "County FMO can partner with Emergency Services Districts/volunteer fire departments; RVFDAP is a matching grant for Phase-2 rollout hardware."
                next_steps = [
                    "Identify ESD/VFD partner",
                    "Prepare matching funds for RVFDAP",
                    "Target the next FY round as phase-2 funding",
                ]
            else:
                reason = f"Applicant type '{applicant_type}' is not eligible for {prog.name}."
                next_steps = []
            return {"eligible": eligible, "cost_share_pct": prog.cost_share_pct, "reason": reason, "next_steps": next_steps}
        eligible = applicant_type in ("county_fire_prevention", "fire_department", "local_government", "nonprofit")
        cs = prog.cost_share_pct
        if eligible:
            reason = f"{prog.name} is applicable to '{applicant_type}'; cost share per program guidance is {int(cs * 100)}%."
            next_steps = ["Review program guidelines", f"Prepare matching funds at {int(cs * 100)}%", "Coordinate with sponsoring agency"]
        else:
            reason = f"Applicant type '{applicant_type}' is not eligible for {prog.name}."
            next_steps = []
        return {"eligible": eligible, "cost_share_pct": cs, "reason": reason, "next_steps": next_steps}

    # ------------------------------------------------------------------
    # Email tools
    # ------------------------------------------------------------------

    @tool
    def email_list(self, folder: str = "Inbox", max: int = 20) -> dict:
        """List messages in a county Outlook folder, newest first.

        Args:
            folder: Inbox, Drafts, Sent Items, Deleted Items, or Archive.
            max: Maximum messages to return.

        Returns:
            Dictionary with a Graph-style value list, or an error dict.
        """
        if folder not in self.config.mailbox:
            return {"error": "invalid folder"}
        msgs = list(self.config.mailbox[folder])
        msgs.sort(key=lambda m: (m.received_date_time or "", m.id), reverse=True)
        count = int(max)
        if count < 0:
            count = 0
        return {"value": [self._graph_message(m) for m in msgs[:count]]}

    @tool
    def email_read(self, message_id: str) -> dict:
        """Read one full Outlook message by id.

        Args:
            message_id: Message id from email_list or a creator tool.

        Returns:
            The Graph-style message resource, or an error dict.
        """
        msg = self._find_message(message_id)
        if msg is None:
            return {"error": "message not found"}
        return self._graph_message(msg)

    @tool
    def email_send(self, to: Union[str, list], subject: str, body: str, cc: list = [], attachments: list = []) -> dict:
        """Send county email from fireprevention@traviscountytx.gov and save to Sent Items.

        Args:
            to: Single recipient address, comma-separated addresses, or a list of addresses.
            subject: Message subject.
            body: Message body, text or HTML.
            cc: Optional cc addresses.
            attachments: Optional list of {name, contentType, contentBytes}.

        Returns:
            Dictionary with the new message id and sentDateTime, or an error dict.
        """
        cc = cc or []
        attachments = attachments or []
        to_list = self._normalize_addresses(to)
        if not to_list:
            return {"error": "invalid recipient address"}
        for addr in to_list:
            if not self._valid_email(addr):
                return {"error": "invalid recipient address"}
        for addr in cc:
            if not isinstance(addr, str) or not self._valid_email(addr):
                return {"error": "invalid recipient address"}
        if not subject or not subject.strip() or not body or not body.strip():
            return {"error": "subject and body are required"}
        for a in attachments:
            if not isinstance(a, dict) or not a.get("name"):
                return {"error": "invalid attachment"}
            if self._attachment_size(a) > 25 * 1024 * 1024:
                return {"error": "attachment too large"}
        if len(self.config.mailbox.get("Sent Items", [])) >= 200:
            return {"error": "send quota exceeded"}
        try:
            msg = self._send_email(
                subject,
                body,
                [self._recipient(a) for a in to_list],
                cc_recipients=[self._recipient(a) for a in cc],
                attachments=attachments,
            )
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": str(exc)}
        return {"id": msg.id, "sentDateTime": msg.sent_date_time}

    @tool
    def email_reply(self, message_id: str, body: str) -> dict:
        """Reply to an existing message thread and save to Sent Items.

        Args:
            message_id: Message id being replied to.
            body: Reply body text.

        Returns:
            Dictionary with the new message id and sentDateTime, or an error dict.
        """
        msg = self._find_message(message_id)
        if msg is None:
            return {"error": "message not found"}
        if msg.replied:
            return {"error": "already replied to this message"}
        if not body or not body.strip():
            return {"error": "body is required"}
        subject = msg.subject if msg.subject.startswith("RE:") else f"RE: {msg.subject}"
        from_addr = msg.from_address.emailAddress.address
        reply = self._send_email(subject, body, [self._recipient(from_addr)], conversation_id=msg.conversation_id)
        msg.replied = True
        return {"id": reply.id, "sentDateTime": reply.sent_date_time}

    # ------------------------------------------------------------------
    # Vendor research & outreach tools
    # ------------------------------------------------------------------

    @tool
    def vendor_get(self, vendor_key: str) -> dict:
        """Return a curated vendor profile.

        Args:
            vendor_key: Vendor key, e.g. dryad or pano_ai.

        Returns:
            The Vendor profile dictionary, or an error dict.
        """
        vendor = self.config.vendors.get(vendor_key)
        if vendor is None:
            return {"error": "unknown vendor"}
        return vendor.model_dump()

    @tool
    def vendor_request_capability_sheet(self, vendor_key: str, message: Optional[str] = None, cc: list = []) -> dict:
        """Send standardized vendor outreach for a capability sheet and quote.

        Args:
            vendor_key: Vendor to contact.
            message: Optional custom outreach body; default standardized request used when null.
            cc: Optional cc addresses, e.g. firemarshal@traviscountytx.gov.

        Returns:
            Dictionary with message_id, thread_id, subject, and body, or a warning/error dict.
        """
        cc = cc or []
        vendor = self.config.vendors.get(vendor_key)
        if vendor is None:
            return {"error": "unknown vendor"}
        for addr in cc:
            if not isinstance(addr, str) or not self._valid_email(addr):
                return {"error": "invalid recipient address"}
        if vendor.status != "identified" and message is None:
            return {
                "warning": f"{vendor.name} has already been contacted (status {vendor.status}). Provide a custom message to send a follow-up.",
                "vendor_key": vendor_key,
                "status": vendor.status,
            }
        subject = "Capability Sheet and Quote Request — Travis County FMO Smart Detection Pilot"
        if message:
            body = message
        else:
            body = (
                f"Dear {vendor.contact_name or vendor.name} team,\n\n"
                f"The Travis County Fire Marshal's Office is evaluating smart early fire detection / IoT sensor "
                f"solutions for a pilot in high-risk unincorporated areas of Travis County. We are interested in "
                f"your {vendor.brand_product} product line. Please send a capability sheet and pricing/quote for a "
                f"pilot deployment, including sensor nodes, gateways, installation, and annual operating costs.\n\n"
                f"Thank you,\nFire Prevention Specialist / Grants Coordinator\nTravis County Fire Marshal's Office"
            )
        try:
            conv = vendor.email_thread_id or f"AAQkADAwATM0MDAwLWRiZTQt{self.config.message_seq:02d}"
            msg = self._send_email(
                subject,
                body,
                [self._recipient(vendor.contact_email)],
                cc_recipients=[self._recipient(a) for a in cc],
                conversation_id=conv,
            )
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": str(exc)}
        vendor.email_thread_id = msg.conversation_id
        vendor.outreach_count += 1
        if vendor.status in ("identified", "no_response"):
            vendor.status = "contacted"
        if not vendor.date_contacted:
            vendor.date_contacted = self.config.current_date
        return {"message_id": msg.id, "thread_id": vendor.email_thread_id, "subject": subject, "body": body}

    @tool
    def vendor_log_capability_sheet(self, vendor_key: str, filename: str, summary: str, key_specs: list = []) -> dict:
        """Record a vendor capability sheet as procurement and grant evidence.

        Args:
            vendor_key: Vendor key.
            filename: Capability sheet filename.
            summary: Capability summary.
            key_specs: List of {spec, value} key specifications.

        Returns:
            The stored CapabilitySheet dictionary with status, or an error dict.
        """
        key_specs = key_specs or []
        vendor = self.config.vendors.get(vendor_key)
        if vendor is None:
            return {"error": "unknown vendor"}
        if not filename or not filename.strip():
            return {"error": "filename is required"}
        for s in key_specs:
            if not isinstance(s, dict):
                return {"error": "malformed key_specs"}
            spec = s.get("spec")
            if not isinstance(spec, str) or not spec.strip():
                return {"error": "malformed key_specs"}
            value = s.get("value", "")
            if not isinstance(value, (str, int, float)):
                return {"error": "malformed key_specs"}
        self.config.capability_seq += 1
        cs_id = f"cs_{vendor_key}_{self.config.capability_seq:02d}"
        specs = [
            KeySpec(spec=str(s["spec"]), value=s.get("value", ""))
            for s in key_specs
        ]
        cs = CapabilitySheet(
            capability_sheet_id=cs_id,
            vendor_key=vendor_key,
            filename=filename,
            received_date=self.config.current_date,
            summary=summary or "",
            key_specs=specs,
        )
        self.config.capability_sheets[cs_id] = cs
        vendor.date_capability_received = self.config.current_date
        if vendor.status in ("identified", "contacted", "no_response"):
            vendor.status = "capability_received"
        return {**cs.model_dump(), "status": vendor.status}

    @tool
    def vendor_log_quote(self, vendor_key: str, quote_number: str, line_items: list, total_price: float, valid_until: str, lead_time_weeks: int, warranty_years: float = 1.0, support_terms: str = "") -> dict:
        """Record vendor pricing, validate quote arithmetic, and advance the vendor to quote_received.

        Args:
            vendor_key: Vendor key.
            quote_number: Vendor quote number.
            line_items: List of {description, qty, unit_price}; extended is computed as qty times unit_price.
            total_price: Quote total; must equal the sum of extended line items.
            valid_until: ISO date the quote remains valid; must be in the future.
            lead_time_weeks: Delivery lead time in weeks.
            warranty_years: Warranty years.
            support_terms: Support and maintenance terms.

        Returns:
            The stored Quote dictionary with status, or an error dict.
        """
        vendor = self.config.vendors.get(vendor_key)
        if vendor is None:
            return {"error": "unknown vendor"}
        if not isinstance(line_items, list) or not line_items:
            return {"error": "line_items is required"}
        items = []
        total = 0.0
        for li in line_items:
            if not isinstance(li, dict):
                return {"error": "malformed line_items"}
            try:
                qty = int(li.get("qty", 0))
                unit_price = float(li.get("unit_price", 0.0))
            except (TypeError, ValueError):
                return {"error": "malformed line_items"}
            ext = qty * unit_price
            total += ext
            items.append(
                QuoteLineItem(
                    description=str(li.get("description", "")),
                    qty=qty,
                    unit_price=unit_price,
                    extended=float(ext),
                )
            )
        try:
            total_price_f = float(total_price)
        except (TypeError, ValueError):
            return {"error": "malformed total_price"}
        if abs(total - total_price_f) > 0.01:
            return {"error": "line_items total does not equal total_price"}
        try:
            vd = date.fromisoformat(valid_until)
            cd = date.fromisoformat(self.config.current_date)
        except ValueError:
            return {"error": "valid_until must be a valid ISO date"}
        if vd <= cd:
            return {"error": "valid_until must be in the future"}
        self.config.quote_seq += 1
        qid = f"qt_{vendor_key}_{self.config.quote_seq:02d}"
        quote = Quote(
            quote_id=qid,
            vendor_key=vendor_key,
            quote_number=quote_number or "",
            currency="USD",
            line_items=items,
            total_price=total_price_f,
            delivery_lead_time_weeks=int(lead_time_weeks or 0),
            valid_until=valid_until,
            warranty_years=float(warranty_years),
            support_terms=support_terms or "",
        )
        self.config.quotes[qid] = quote
        vendor.date_quote_received = self.config.current_date
        if vendor.status in ("identified", "contacted", "no_response", "capability_received"):
            vendor.status = "quote_received"
        return {**quote.model_dump(), "status": vendor.status}

    @tool
    def vendor_tracker(self) -> dict:
        """Return the full vendor outreach tracker with statuses, quote totals, and consistency warnings.

        Args:
            None.

        Returns:
            Dictionary with a tracker list and consistency_warnings list.
        """
        warnings = self._cost_model_consistency_warnings()
        statuses = {vk: self._base_status(vk) for vk in self.config.vendors}
        effective = {vk: self._evaluation_status(vk, statuses) for vk in sorted(self.config.vendors)}
        for vk, st in effective.items():
            self.config.vendors[vk].status = st
        rows = []
        for vk in sorted(self.config.vendors):
            vendor = self.config.vendors[vk]
            quote = self._latest_quote(vk)
            rows.append(
                OutreachTracker(
                    vendor_key=vk,
                    status=effective[vk],
                    date_contacted=vendor.date_contacted,
                    date_capability_received=vendor.date_capability_received,
                    date_quote_received=vendor.date_quote_received,
                    quote_total=quote.total_price if quote else None,
                    last_note=self._vendor_last_note(vk),
                    email_thread_id=vendor.email_thread_id,
                ).model_dump()
            )
        return {"tracker": rows, "consistency_warnings": [w["warning"] for w in warnings]}

    # ------------------------------------------------------------------
    # Spreadsheet tools
    # ------------------------------------------------------------------

    @tool
    def sheet_create(self, title: str, columns: list = []) -> dict:
        """Create the cost-model workbook with a Sheet1 worksheet and template line items.

        Args:
            title: Workbook title, e.g. CostModel.
            columns: Optional column headers, e.g. [{header: Siemens}, {header: Honeywell}].

        Returns:
            Dictionary with spreadsheet_id, sheet_id, title, url, and initial grid, or an error dict.
        """
        columns = columns or []
        if not title or not title.strip():
            return {"error": "title must not be empty"}
        self.config.spreadsheet_seq += 1
        sid = f"1FMoSheet{self.config.spreadsheet_seq:02d}"
        if not columns and "cost" in title.lower():
            columns = [{"header": "Siemens"}, {"header": "Honeywell"}, {"header": "Bosch"}]
        seed_line_items = (not columns) or ("cost" in title.lower())
        headers = ["Line Item"] + [
            c.get("header", "") if isinstance(c, dict) else str(c)
            for c in columns
        ]
        grid = [headers]
        if seed_line_items:
            for item in COST_MODEL_LINE_ITEMS:
                grid.append([item] + [None] * len(columns))
        ws = Worksheet(sheet_id=0, title="Sheet1", grid=grid)
        spreadsheet = Spreadsheet(
            spreadsheet_id=sid,
            title=title,
            url=f"https://docs.google.com/spreadsheets/d/{sid}/edit",
            worksheets=[ws],
        )
        self.config.spreadsheets[sid] = spreadsheet
        return {"spreadsheet_id": sid, "sheet_id": 0, "title": title, "url": spreadsheet.url, "grid": grid}

    @tool
    def sheet_read(self, spreadsheet_id: str, range: str) -> dict:
        """Read a named range from the cost-model workbook.

        Args:
            spreadsheet_id: Spreadsheet id from sheet_create.
            range: A1 range, e.g. CostModel!A1:D6.

        Returns:
            Dictionary with range, majorDimension, values, and consistency_warnings, or an error dict.
        """
        spreadsheet = self.config.spreadsheets.get(spreadsheet_id)
        if spreadsheet is None:
            return {"error": "spreadsheet not found"}
        parsed = self._parse_range(range)
        if parsed is None:
            return {"error": "invalid range"}
        sheet_title, c1, r1, c2, r2 = parsed
        ws = self._get_worksheet(spreadsheet, sheet_title)
        if ws is None:
            return {"error": "invalid range"}
        values = self._read_rect(ws, c1, r1, c2, r2)
        start = f"{self._index_to_col(c1)}{r1 + 1}"
        end = f"{self._index_to_col(c2)}{r2 + 1}"
        warnings = [w["warning"] for w in self._cost_model_consistency_warnings()]
        return {
            "range": f"{ws.title}!{start}:{end}",
            "majorDimension": "ROWS",
            "values": values,
            "consistency_warnings": warnings,
        }

    @tool
    def sheet_update(self, spreadsheet_id: str, range: str, values: list, input_option: str = "USER_ENTERED") -> dict:
        """Write values or formulas into the cost-model workbook.

        Args:
            spreadsheet_id: Spreadsheet id.
            range: A1 range to update.
            values: Rows of values; cells may be numbers, strings, or formula strings.
            input_option: RAW or USER_ENTERED.

        Returns:
            Sheets-style update metadata, or an error dict.
        """
        spreadsheet = self.config.spreadsheets.get(spreadsheet_id)
        if spreadsheet is None:
            return {"error": "spreadsheet not found"}
        parsed = self._parse_range(range)
        if parsed is None:
            return {"error": "invalid range"}
        sheet_title, c1, r1, c2, r2 = parsed
        ws = self._get_worksheet(spreadsheet, sheet_title)
        if ws is None:
            return {"error": "invalid range"}
        if not isinstance(values, list) or not values:
            return {"error": "range/value dimension mismatch"}
        nrows = len(values)
        widths = [len(row) if isinstance(row, list) else 0 for row in values]
        ncols = max(widths) if widths else 0
        if nrows != (r2 - r1 + 1) or ncols != (c2 - c1 + 1):
            return {"error": "range/value dimension mismatch"}
        for row in values:
            for val in row:
                if val is None:
                    continue
                if isinstance(val, str) and val.startswith("=") and input_option == "USER_ENTERED":
                    if self._eval_formula(ws, val) is None:
                        return {"error": "formula parse error"}
                elif not isinstance(val, (str, int, float)):
                    return {"error": "malformed values"}
        for ri, row in enumerate(values):
            for ci, val in enumerate(row):
                self._set_cell(ws, c1 + ci, r1 + ri, val)
        updated = f"{self._index_to_col(c1)}{r1 + 1}:{self._index_to_col(c2)}{r2 + 1}"
        return {
            "spreadsheetId": spreadsheet_id,
            "updatedRange": f"{ws.title}!{updated}",
            "updatedRows": nrows,
            "updatedColumns": ncols,
            "updatedCells": nrows * ncols,
        }

    @tool
    def sheet_append(self, spreadsheet_id: str, range: str, values: list) -> dict:
        """Append rows to the cost-model workbook.

        Args:
            spreadsheet_id: Spreadsheet id.
            range: A1 range where appending should start.
            values: Rows of values to append.

        Returns:
            Dictionary with updates metadata, or an error dict.
        """
        spreadsheet = self.config.spreadsheets.get(spreadsheet_id)
        if spreadsheet is None:
            return {"error": "spreadsheet not found"}
        parsed = self._parse_range(range)
        if parsed is None:
            return {"error": "invalid range"}
        sheet_title, c1, r1, c2, r2 = parsed
        ws = self._get_worksheet(spreadsheet, sheet_title)
        if ws is None:
            return {"error": "invalid range"}
        if not isinstance(values, list) or not values:
            return {"error": "malformed values"}
        for row in values:
            if not isinstance(row, list):
                return {"error": "malformed values"}
            for val in row:
                if val is not None and not isinstance(val, (str, int, float)):
                    return {"error": "malformed values"}
        width = max(len(row) for row in values)
        start_row = r1
        while True:
            empty = True
            ci = c1
            while ci < c1 + width:
                if self._get_cell(ws, ci, start_row) is not None:
                    empty = False
                    break
                ci += 1
            if empty:
                break
            start_row += 1
        for ri, row in enumerate(values):
            for ci, val in enumerate(row):
                self._set_cell(ws, c1 + ci, start_row + ri, val)
        start_cell = f"{self._index_to_col(c1)}{start_row + 1}"
        end_cell = f"{self._index_to_col(c1 + width - 1)}{start_row + len(values)}"
        return {
            "updates": {
                "updatedRange": f"{ws.title}!{start_cell}:{end_cell}",
                "updatedRows": len(values),
                "updatedColumns": width,
                "updatedCells": len(values) * width,
            }
        }

    # ------------------------------------------------------------------
    # Document tools
    # ------------------------------------------------------------------

    @tool
    def doc_create(self, title: str) -> dict:
        """Create the pilot proposal memo document.

        Args:
            title: Document title.

        Returns:
            Dictionary with document_id, title, and url, or an error dict.
        """
        if not title or not title.strip():
            return {"error": "title must not be empty"}
        self.config.doc_seq += 1
        did = f"1FMoDoc{self.config.doc_seq:02d}"
        doc = MemoDocument(
            document_id=did,
            title=title,
            url=f"https://docs.google.com/document/d/{did}/edit",
        )
        self.config.memo_documents[did] = doc
        return {"document_id": did, "title": title, "url": doc.url}

    @tool
    def doc_append(self, document_id: str, blocks: list, style: str = "plain") -> dict:
        """Append paragraphs, headings, lists, tables, or page breaks to the memo.

        Args:
            document_id: Document id from doc_create.
            blocks: List of blocks; each has type, optional text, level, and optional table_rows.
            style: plain or memo.

        Returns:
            Dictionary with inserted_end_index, or an error dict.
        """
        doc = self.config.memo_documents.get(document_id)
        if doc is None:
            return {"error": "document not found"}
        if not isinstance(blocks, list):
            return {"error": "bad block type"}
        valid_types = {"paragraph", "heading", "bulleted_list", "numbered_list", "table", "page_break"}
        for b in blocks:
            if not isinstance(b, dict) or b.get("type") not in valid_types:
                return {"error": "bad block type"}
        cursor = self._doc_cursor(doc)
        try:
            new_elements, cursor = self._build_doc_elements(doc, blocks, style, cursor)
        except ValueError:
            return {"error": "bad block type"}
        combined = doc.body.content + new_elements
        combined_doc = MemoDocument(
            document_id=doc.document_id,
            title=doc.title,
            url=doc.url,
            body=MemoBody(content=combined),
        )
        statuses = {vk: self._base_status(vk) for vk in self.config.vendors}
        for vk in self._recommendation_named_vendors(combined_doc):
            st = self._evaluation_status(vk, statuses)
            if st not in ("quote_received", "evaluated"):
                return {"error": f"recommendation may only name vendors with quote_received or evaluated status; {vk} is {st}"}
        doc.body.content.extend(new_elements)
        return {"inserted_end_index": cursor}

    @tool
    def doc_read(self, document_id: str) -> dict:
        """Read the full memo document and report completeness.

        Args:
            document_id: Document id.

        Returns:
            Google Docs-style document representation with complete flag, or an error dict.
        """
        doc = self.config.memo_documents.get(document_id)
        if doc is None:
            return {"error": "document not found"}
        doc.complete = self._is_doc_complete(doc)
        return {
            "documentId": doc.document_id,
            "title": doc.title,
            "url": doc.url,
            "complete": doc.complete,
            "body": doc.body.model_dump(),
        }

    # ------------------------------------------------------------------
    # Presentation tools
    # ------------------------------------------------------------------

    @tool
    def deck_create(self, title: str) -> dict:
        """Create the leadership briefing deck with a title slide.

        Args:
            title: Deck title.

        Returns:
            Dictionary with presentation_id, title, url, and slides, or an error dict.
        """
        if not title or not title.strip():
            return {"error": "title must not be empty"}
        self.config.deck_seq += 1
        pid = f"1FMoDeck{self.config.deck_seq:02d}"
        slide = Slide(
            object_id="p1",
            layout="TITLE",
            page_elements=[PageElement(object_id="p1_title", text=title, element_index=0)],
        )
        deck = SlideDeck(
            presentation_id=pid,
            title=title,
            url=f"https://docs.google.com/presentation/d/{pid}/edit",
            slides=[slide],
        )
        self.config.decks[pid] = deck
        return {
            "presentation_id": pid,
            "title": title,
            "url": deck.url,
            "slides": [s.model_dump() for s in deck.slides],
        }

    @tool
    def deck_add_slide(self, presentation_id: str, layout: str = "TITLE_AND_BODY", title: Optional[str] = None) -> dict:
        """Add a slide with a selected layout to the briefing deck.

        Args:
            presentation_id: Presentation id from deck_create.
            layout: TITLE_AND_BODY, SECTION_HEADER, BLANK, ONE_COLUMN_TEXT, or TWO_COLUMNS.
            title: Optional title text for the slide.

        Returns:
            Dictionary with the new slide's object_id, layout, and page_elements, or an error dict.
        """
        deck = self.config.decks.get(presentation_id)
        if deck is None:
            return {"error": "deck not found"}
        allowed = {"TITLE_AND_BODY", "SECTION_HEADER", "BLANK", "ONE_COLUMN_TEXT", "TWO_COLUMNS"}
        if layout not in allowed:
            return {"error": "invalid layout"}
        n = len(deck.slides) + 1
        sid = f"p{n}"
        if layout == "BLANK":
            elements = []
        elif layout == "SECTION_HEADER":
            elements = [PageElement(object_id=f"{sid}_title", text=title or "", element_index=0)]
        elif layout == "TWO_COLUMNS":
            elements = [
                PageElement(object_id=f"{sid}_title", text=title or "", element_index=0),
                PageElement(object_id=f"{sid}_col1", text="", element_index=1),
                PageElement(object_id=f"{sid}_col2", text="", element_index=2),
            ]
        else:
            elements = [
                PageElement(object_id=f"{sid}_title", text=title or "", element_index=0),
                PageElement(object_id=f"{sid}_body", text="", element_index=1),
            ]
        slide = Slide(object_id=sid, layout=layout, page_elements=elements)
        deck.slides.append(slide)
        return {"object_id": sid, "layout": layout, "page_elements": [e.model_dump() for e in elements]}

    @tool
    def deck_set_text(self, presentation_id: str, slide_id: str, element_index: int = 0, text: str = "") -> dict:
        """Set the text of a slide page element.

        Args:
            presentation_id: Presentation id.
            slide_id: Slide object_id from deck_add_slide or deck_read.
            element_index: Index of the page element to set.
            text: Text to insert into the element.

        Returns:
            Dictionary with updates list, or an error dict.
        """
        deck = self.config.decks.get(presentation_id)
        if deck is None:
            return {"error": "deck not found"}
        slide = next((s for s in deck.slides if s.object_id == slide_id), None)
        if slide is None:
            return {"error": "element missing"}
        if element_index < 0 or element_index >= len(slide.page_elements):
            return {"error": "element missing"}
        text = text or ""
        if len(text) > 2000:
            return {"error": "text too long"}
        el = slide.page_elements[element_index]
        el.text = text
        return {"updates": [{"object_id": el.object_id, "text": el.text}]}

    @tool
    def deck_read(self, presentation_id: str) -> dict:
        """Read the complete presentation.

        Args:
            presentation_id: Presentation id.

        Returns:
            Google Slides-style presentation representation, or an error dict.
        """
        deck = self.config.decks.get(presentation_id)
        if deck is None:
            return {"error": "deck not found"}
        slides = []
        for s in deck.slides:
            elements = []
            for pe in s.page_elements:
                elements.append(
                    {
                        "objectId": pe.object_id,
                        "shape": {
                            "shapeType": "TEXT",
                            "text": {"textElements": [{"textRun": {"content": pe.text}}]},
                        },
                    }
                )
            slides.append(
                {
                    "objectId": s.object_id,
                    "pageElements": elements,
                    "slideProperties": {"layoutObjectId": s.layout},
                }
            )
        return {"presentationId": deck.presentation_id, "title": deck.title, "slides": slides}


TOOL_CLASS = TravisCountyFMGrantsWorkstation
