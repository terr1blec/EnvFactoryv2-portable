"""BuildingPortfolioBenchmarkingDesk.

A benchmarking service provider's compliance desk over one ENERGY STAR Portfolio Manager
account (accountId 87656).  The desk answers inbound connection and property/meter share
requests, loads utility meter consumption into complete 12-month metric years, computes
ENERGY STAR property metrics and score-eligibility blockers, records professional
verification, tracks ENERGY STAR certifications (score >= 75, valid 12 months) and files
the jurisdiction's annual benchmarking submission (NYC Local Law 84 with the Aug 1 /
Nov 1 / Feb 1 quarterly fallbacks and $500 per missed deadline capped at $2,000/yr).
"""

import calendar
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ONE_DAY = timedelta(days=1)

# ---------------------------------------------------------------------------
# Static conversion / policy tables
# ---------------------------------------------------------------------------

UNIT_TO_KBtu: Dict[str, float] = {
    "kWh": 3.412,
    "MWh": 3412.0,
    "therms": 100.0,
    "ccf": 100.0,
    "Mcf": 1000.0,
    "kBtu": 1.0,
    "MBtu": 1000.0,
    "GJ": 947.8,
    "Gallons": 138.0,
    "Litres": 36.6,
    "Tons": 15400.0,
    "Short Tons": 15400.0,
    "lbs": 7.7,
    "\u00b3ft": 1.03,
    "ft\u00b3": 1.03,
}

SOURCE_FACTORS: Dict[str, float] = {
    "Electric - Grid Purchase": 2.80,
    "Electric - Onsite Renewable": 1.00,
    "Natural Gas": 1.05,
    "District Steam": 1.20,
    "District Hot Water": 1.20,
    "District Chilled Water": 0.90,
    "Fuel Oil (No. 2)": 1.01,
    "Fuel Oil (No. 6)": 1.01,
    "Propane": 1.01,
    "Diesel": 1.01,
    "Kerosene": 1.01,
    "Wood": 1.00,
    "Municipal Waste - Landfilled": 1.00,
    "Municipal Waste - Incinerated": 1.00,
    "IT Equipment Energy": 2.80,
}

GHG_FACTORS: Dict[str, float] = {
    "Electric - Grid Purchase": 0.0000634,
    "Electric - Onsite Renewable": 0.0,
    "Natural Gas": 0.0000531,
    "District Steam": 0.0000620,
    "District Hot Water": 0.0000620,
    "District Chilled Water": 0.0000540,
    "Fuel Oil (No. 2)": 0.0000745,
    "Fuel Oil (No. 6)": 0.0000758,
    "Propane": 0.0000630,
    "Diesel": 0.0000737,
    "Kerosene": 0.0000715,
    "Wood": 0.0,
    "Municipal Waste - Landfilled": 0.0000600,
    "Municipal Waste - Incinerated": 0.0000600,
    "IT Equipment Energy": 0.0000634,
}

MEDIAN_EUI: Dict[str, float] = {
    "Office": 90.0,
    "Bank Branch": 92.0,
    "Courthouse": 88.0,
    "Financial Office": 92.0,
    "K-12 School": 70.0,
    "Retail Store": 80.0,
    "Wholesale Club/Supercenter": 84.0,
    "Distribution Center": 40.0,
    "Non-Refrigerated Warehouse": 40.0,
    "Refrigerated Warehouse": 62.0,
    "Convenience Store": 95.0,
    "Religious Worship Facility": 45.0,
    "Hospital": 200.0,
    "Hotel": 110.0,
    "Multifamily Housing": 60.0,
    "Senior Living Community": 65.0,
    "Residence Hall/Dormitory": 65.0,
    "Barracks": 65.0,
    "Wastewater Treatment Plant": 200.0,
    "Data Center": 500.0,
}
MEDIAN_WATER_EUI = 45.0

EXEMPT_HOUR_TYPES = {"Hotel", "Hospital", "Religious Worship Facility"}
SINGLE_BUILDING_EXEMPT_TYPES = {
    "K-12 School", "Hospital", "Hotel", "Multifamily Housing", "Senior Living Community",
}
WORKER_EXEMPT_TYPES = {"K-12 School"}

REFERENCE_TABLES: Dict[str, List[dict]] = {
    "property_types": [
        {"code": "Office", "description": "Office", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": "Office"}},
        {"code": "Bank Branch", "description": "Bank Branch", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": "Office"}},
        {"code": "Courthouse", "description": "Courthouse", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": "Office"}},
        {"code": "Financial Office", "description": "Financial Office", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": "Office"}},
        {"code": "Retail Store", "description": "Retail Store", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": "Retail Store"}},
        {"code": "Wholesale Club/Supercenter", "description": "Wholesale Club/Supercenter", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": "Retail Store"}},
        {"code": "Distribution Center", "description": "Distribution Center", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": "Warehouse"}},
        {"code": "Non-Refrigerated Warehouse", "description": "Non-Refrigerated Warehouse", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": "Warehouse"}},
        {"code": "Refrigerated Warehouse", "description": "Refrigerated Warehouse", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": "Warehouse"}},
        {"code": "K-12 School", "description": "K-12 School", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": None}},
        {"code": "Convenience Store", "description": "Convenience Store", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": None}},
        {"code": "Religious Worship Facility", "description": "Religious Worship Facility", "attributes": {"eligible": True, "min_gfa_sq_ft": 1000, "parent_model": None}},
        {"code": "Hospital", "description": "Hospital", "attributes": {"eligible": True, "min_gfa_sq_ft": 20000, "parent_model": None}},
        {"code": "Hotel", "description": "Hotel", "attributes": {"eligible": True, "min_gfa_sq_ft": None, "parent_model": None}},
        {"code": "Multifamily Housing", "description": "Multifamily Housing", "attributes": {"eligible": True, "min_gfa_sq_ft": None, "parent_model": None}},
        {"code": "Senior Living Community", "description": "Senior Living Community", "attributes": {"eligible": True, "min_gfa_sq_ft": None, "parent_model": None}},
        {"code": "Residence Hall/Dormitory", "description": "Residence Hall/Dormitory", "attributes": {"eligible": True, "min_gfa_sq_ft": None, "parent_model": None}},
        {"code": "Barracks", "description": "Barracks", "attributes": {"eligible": True, "min_gfa_sq_ft": None, "parent_model": None}},
        {"code": "Wastewater Treatment Plant", "description": "Wastewater Treatment Plant", "attributes": {"eligible": True, "min_gfa_sq_ft": None, "parent_model": None}},
        {"code": "Data Center", "description": "Data Center", "attributes": {"eligible": True, "min_gfa_sq_ft": None, "parent_model": None}},
        {"code": "Parking", "description": "Parking", "attributes": {"eligible": False, "min_gfa_sq_ft": None, "parent_model": None}},
    ],
    "meter_types": [
        {"code": "Electric - Grid Purchase", "description": "Electric - Grid Purchase", "attributes": {"unit_of_measure": "kWh", "metered": True}},
        {"code": "Electric - Onsite Renewable", "description": "Electric - Onsite Renewable", "attributes": {"unit_of_measure": "kWh", "metered": True}},
        {"code": "Natural Gas", "description": "Natural Gas", "attributes": {"unit_of_measure": "therms", "metered": False}},
        {"code": "District Steam", "description": "District Steam", "attributes": {"unit_of_measure": "kBtu", "metered": True}},
        {"code": "District Hot Water", "description": "District Hot Water", "attributes": {"unit_of_measure": "kBtu", "metered": True}},
        {"code": "District Chilled Water", "description": "District Chilled Water", "attributes": {"unit_of_measure": "kBtu", "metered": True}},
        {"code": "Fuel Oil (No. 2)", "description": "Fuel Oil (No. 2)", "attributes": {"unit_of_measure": "Gallons", "metered": False}},
        {"code": "Fuel Oil (No. 6)", "description": "Fuel Oil (No. 6)", "attributes": {"unit_of_measure": "Gallons", "metered": False}},
        {"code": "Propane", "description": "Propane", "attributes": {"unit_of_measure": "Gallons", "metered": False}},
        {"code": "Diesel", "description": "Diesel", "attributes": {"unit_of_measure": "Gallons", "metered": False}},
        {"code": "Kerosene", "description": "Kerosene", "attributes": {"unit_of_measure": "Gallons", "metered": False}},
        {"code": "Wood", "description": "Wood", "attributes": {"unit_of_measure": "Tons", "metered": False}},
        {"code": "Water", "description": "Water", "attributes": {"unit_of_measure": "Gallons", "metered": True}},
        {"code": "Municipal Waste - Landfilled", "description": "Municipal Waste - Landfilled", "attributes": {"unit_of_measure": "Tons", "metered": False}},
        {"code": "Municipal Waste - Incinerated", "description": "Municipal Waste - Incinerated", "attributes": {"unit_of_measure": "Tons", "metered": False}},
        {"code": "IT Equipment Energy", "description": "IT Equipment Energy", "attributes": {"unit_of_measure": "kWh", "metered": True}},
    ],
    "units_of_measure": [
        {"code": c, "description": c, "attributes": {"to_kbtu": UNIT_TO_KBtu.get(c)}}
        for c in ["kWh", "MWh", "therms", "ccf", "Mcf", "kBtu", "MBtu", "GJ", "Gallons",
                  "Litres", "Tons", "Short Tons", "lbs", "ft\u00b3"]
    ],
    "metric_names": [
        {"code": "score", "description": "ENERGY STAR score (1-100)", "attributes": {"uom": None, "verified": True}},
        {"code": "siteTotal", "description": "Total site energy use", "attributes": {"uom": "kBtu", "verified": True}},
        {"code": "sourceTotal", "description": "Total source energy use", "attributes": {"uom": "kBtu", "verified": True}},
        {"code": "directGHGEmissions", "description": "Direct GHG emissions", "attributes": {"uom": "Metric Tons CO2e", "verified": True}},
        {"code": "inDirectGHGEmissions", "description": "Indirect GHG emissions", "attributes": {"uom": "Metric Tons CO2e", "verified": True}},
        {"code": "totalGHGEmissions", "description": "Total GHG emissions", "attributes": {"uom": "Metric Tons CO2e", "verified": True}},
        {"code": "siteEUI", "description": "Site energy use intensity", "attributes": {"uom": "kBtu/ft\u00b2", "verified": False}},
        {"code": "sourceEUI", "description": "Source energy use intensity", "attributes": {"uom": "kBtu/ft\u00b2", "verified": False}},
        {"code": "weatherNormalizedSiteEUI", "description": "Weather normalized site EUI", "attributes": {"uom": "kBtu/ft\u00b2", "verified": False}},
        {"code": "totalGHGEmissionsIntensity", "description": "Total GHG emissions intensity", "attributes": {"uom": "kgCO2e/ft\u00b2", "verified": False}},
        {"code": "waterScore", "description": "ENERGY STAR water score", "attributes": {"uom": None, "verified": False}},
        {"code": "totalWaterUse", "description": "Total water use", "attributes": {"uom": "Gallons", "verified": False}},
        {"code": "waterUseIntensity", "description": "Water use intensity", "attributes": {"uom": "Gallons/ft\u00b2", "verified": False}},
        {"code": "electricityUse", "description": "Grid-purchase electricity use", "attributes": {"uom": "kWh", "verified": False}},
        {"code": "naturalGasUse", "description": "Natural gas use", "attributes": {"uom": "therms", "verified": False}},
        {"code": "energyCost", "description": "Total energy cost", "attributes": {"uom": "USD", "verified": False}},
    ],
    "access_levels": [
        {"code": "Read Write", "description": "Full read and write access", "attributes": {"writable": True}},
        {"code": "Read", "description": "Read-only access", "attributes": {"writable": False}},
        {"code": "None", "description": "No share", "attributes": {"writable": False}},
    ],
    "sharing_actions": [
        {"code": "Accept", "description": "Accept the pending request", "attributes": {}},
        {"code": "Reject", "description": "Reject the pending request", "attributes": {}},
    ],
    "response_statuses": [
        {"code": "Ok", "description": "Request succeeded", "attributes": {"error_code": None}},
        {"code": "Error", "description": "Request failed", "attributes": {"error_code": "-200"}},
    ],
    "http_status_codes": [
        {"code": "200", "description": "Success", "attributes": {}},
        {"code": "201", "description": "Created", "attributes": {}},
        {"code": "202", "description": "Accepted for asynchronous processing", "attributes": {}},
        {"code": "400", "description": "Bad request", "attributes": {}},
        {"code": "401", "description": "Invalid credentials", "attributes": {}},
        {"code": "403", "description": "No access", "attributes": {}},
        {"code": "404", "description": "Missing resource", "attributes": {}},
        {"code": "405", "description": "Method not supported", "attributes": {}},
        {"code": "406", "description": "Unsupported MIME type", "attributes": {}},
        {"code": "415", "description": "Unsupported media type", "attributes": {}},
        {"code": "429", "description": "Rate limit exceeded", "attributes": {}},
        {"code": "500", "description": "Internal error", "attributes": {}},
        {"code": "502", "description": "Maintenance / unavailable", "attributes": {}},
    ],
    "measurement_systems": [
        {"code": "EPA", "description": "EPA (imperial) measurement system", "attributes": {"default": None}},
        {"code": "METRIC", "description": "Metric measurement system", "attributes": {"default": None}},
    ],
    "score_blockers": [
        {"code": "INSUFFICIENT_FULL_MONTHS_OF_DATA", "description": "Twelve full calendar months of energy data are required for all fuels.", "attributes": {"requirement_type": "EnergyUse"}},
        {"code": "GAP_IN_METER_DATA", "description": "No bill data spans the metric year.", "attributes": {"requirement_type": "EnergyUse"}},
        {"code": "OVERLAP_IN_METER_DATA", "description": "Meter entries include overlapping billing periods.", "attributes": {"requirement_type": "EnergyUse"}},
        {"code": "NO_DELIVERED_FUEL_DELIVERY", "description": "A delivered fuel has no delivery in the 12-month period.", "attributes": {"requirement_type": "EnergyUse"}},
        {"code": "NO_ELIGIBLE_PROPERTY_USE", "description": "No property use details are recorded.", "attributes": {"requirement_type": "PropertyType"}},
        {"code": "SINGLE_USE_GFA_BELOW_50_PCT", "description": "More than 50% of GFA must be in a single score-eligible property type.", "attributes": {"requirement_type": "PropertyType"}},
        {"code": "ELIGIBLE_GFA_BELOW_75_PCT", "description": "At least 75% of GFA must be in score-eligible property types.", "attributes": {"requirement_type": "PropertyType"}},
        {"code": "WEEKLY_OPERATING_HOURS_BELOW_MINIMUM", "description": "At least 30 weekly operating hours are required.", "attributes": {"requirement_type": "UseDetail"}},
        {"code": "GFA_BELOW_MINIMUM", "description": "Gross floor area is below the minimum for this property type.", "attributes": {"requirement_type": "Size"}},
        {"code": "FEWER_THAN_ONE_WORKER", "description": "At least one worker on the main shift is required.", "attributes": {"requirement_type": "UseDetail"}},
        {"code": "NOT_A_SINGLE_BUILDING", "description": "The property must be a single building to receive a score.", "attributes": {"requirement_type": "Operations"}},
        {"code": "PROPERTY_TYPE_NOT_ELIGIBLE_FOR_SCORE", "description": "The property type is not eligible for an ENERGY STAR score.", "attributes": {"requirement_type": "PropertyType"}},
        {"code": "WATER_METER_NOT_CONFIGURED", "description": "A water meter exists but is not configured in use.", "attributes": {"requirement_type": "EnergyUse"}},
        {"code": "METRIC_YEAR_INCOMPLETE", "description": "The metric year is not complete for all in-use fuels.", "attributes": {"requirement_type": "EnergyUse"}},
        {"code": "PROPERTY_OUT_OF_OPERATION", "description": "The property is recorded as out of operation.", "attributes": {"requirement_type": "Operations"}},
    ],
    "professional_designations": [
        {"code": "Licensed Professional Engineer (PE)", "description": "Licensed Professional Engineer (PE)", "attributes": {"designation_type_id": "1"}},
        {"code": "Registered Architect (RA)", "description": "Registered Architect (RA)", "attributes": {"designation_type_id": "2"}},
        {"code": "Certified Energy Manager (CEM)", "description": "Certified Energy Manager (CEM)", "attributes": {"designation_type_id": "3"}},
        {"code": "Building Energy Assessment Professional (BEAP)", "description": "Building Energy Assessment Professional (BEAP)", "attributes": {"designation_type_id": "4"}},
        {"code": "Certified Energy Auditor (CEA)", "description": "Certified Energy Auditor (CEA)", "attributes": {"designation_type_id": "5"}},
        {"code": "Existing Building Commissioning Professional (EBCP)", "description": "Existing Building Commissioning Professional (EBCP)", "attributes": {"designation_type_id": "6"}},
        {"code": "Commissioning Authority (CxA)", "description": "Commissioning Authority (CxA)", "attributes": {"designation_type_id": "7"}},
        {"code": "Building Commissioning Professional (BCxP)", "description": "Building Commissioning Professional (BCxP)", "attributes": {"designation_type_id": "8"}},
        {"code": "Certified Measurement & Verification Professional (CMVP)", "description": "Certified Measurement & Verification Professional (CMVP)", "attributes": {"designation_type_id": "9"}},
        {"code": "High Performance Building Design Professional", "description": "High Performance Building Design Professional", "attributes": {"designation_type_id": "10"}},
        {"code": "Certified Lighting Efficiency Professional (CLEP)", "description": "Certified Lighting Efficiency Professional (CLEP)", "attributes": {"designation_type_id": "11"}},
        {"code": "LEED AP", "description": "LEED AP", "attributes": {"designation_type_id": "12"}},
        {"code": "Energy Manager in Training", "description": "Energy Manager in Training", "attributes": {"designation_type_id": "13"}},
        {"code": "Professional Engineer (P.Eng., Canada)", "description": "Professional Engineer (P.Eng., Canada)", "attributes": {"designation_type_id": "14"}},
        {"code": "Registered Energy Advisor", "description": "Registered Energy Advisor", "attributes": {"designation_type_id": "15"}},
    ],
    "certification_statuses": [
        {"code": "NotEligible", "description": "Score below threshold", "attributes": {}},
        {"code": "Eligible", "description": "Score at or above 75", "attributes": {}},
        {"code": "Applied", "description": "Application submitted", "attributes": {}},
        {"code": "Awarded", "description": "Certification awarded", "attributes": {"validity_months": 12}},
        {"code": "Denied", "description": "Application denied", "attributes": {}},
        {"code": "Expired", "description": "Past certified_to", "attributes": {"renewal": "annual"}},
    ],
    "ordinance_deadlines": [
        {"code": "NYC LL84 Annual Benchmarking", "description": "New York City annual benchmarking submission", "attributes": {"jurisdiction": "New York City", "statute_citation": "NYC Admin. Code \u00a728-309.4", "covered_threshold_sq_ft": 25000, "due_date_rule": "May 1", "penalty_rule": "$500 per missed deadline, capped at $2,000 per year"}},
        {"code": "NYC LL84 Q2 Fallback", "description": "Second-quarter fallback deadline", "attributes": {"jurisdiction": "New York City", "statute_citation": "NYC Admin. Code \u00a728-309.4", "covered_threshold_sq_ft": 25000, "due_date_rule": "August 1", "penalty_rule": "$500"}},
        {"code": "NYC LL84 Q3 Fallback", "description": "Third-quarter fallback deadline", "attributes": {"jurisdiction": "New York City", "statute_citation": "NYC Admin. Code \u00a728-309.4", "covered_threshold_sq_ft": 25000, "due_date_rule": "November 1", "penalty_rule": "$500"}},
        {"code": "NYC LL84 Q4 Fallback", "description": "Fourth-quarter fallback deadline", "attributes": {"jurisdiction": "New York City", "statute_citation": "NYC Admin. Code \u00a728-309.4", "covered_threshold_sq_ft": 25000, "due_date_rule": "February 1, following year", "penalty_rule": "$500, annual cap $2,000"}},
        {"code": "NYC LL84 Water Consumption", "description": "Report water consumption where required", "attributes": {"jurisdiction": "New York City", "statute_citation": "NYC Admin. Code \u00a728-309.4", "covered_threshold_sq_ft": 25000, "due_date_rule": "Same dates as annual benchmarking", "penalty_rule": "$500"}},
        {"code": "NYC LL87 Energy Audit", "description": "Energy audit every ten years", "attributes": {"jurisdiction": "New York City", "statute_citation": "NYC Admin. Code \u00a728-308", "covered_threshold_sq_ft": 50000, "due_date_rule": "Every 10 years", "penalty_rule": "Violation"}},
        {"code": "NYC LL87 Retro-commissioning", "description": "Retro-commissioning every ten years", "attributes": {"jurisdiction": "New York City", "statute_citation": "NYC Admin. Code \u00a728-308", "covered_threshold_sq_ft": 50000, "due_date_rule": "Every 10 years, same cycle", "penalty_rule": "Violation"}},
        {"code": "NYC LL97 Annual Emissions Report", "description": "Annual emissions report", "attributes": {"jurisdiction": "New York City", "statute_citation": "NYC Admin. Code \u00a728-320", "covered_threshold_sq_ft": 25000, "due_date_rule": "May 1", "penalty_rule": "Civil penalty"}},
        {"code": "Washington DC BEPS Benchmarking", "description": "District of Columbia benchmarking", "attributes": {"jurisdiction": "Washington DC", "statute_citation": "DC Law 22-257 (BEPS)", "covered_threshold_sq_ft": 25000, "due_date_rule": "April 1", "penalty_rule": "Incremental penalty"}},
        {"code": "Chicago Benchmarking", "description": "Chicago benchmarking ordinance", "attributes": {"jurisdiction": "Chicago", "statute_citation": "Chicago Mun. Code 18-14", "covered_threshold_sq_ft": 50000, "due_date_rule": "June 1", "penalty_rule": "Daily penalty"}},
        {"code": "Boston BERDO", "description": "Boston Building Emissions Reduction and Disclosure", "attributes": {"jurisdiction": "Boston", "statute_citation": "BERDO 2.0", "covered_threshold_sq_ft": 20000, "due_date_rule": "May 15", "penalty_rule": "Civil penalty"}},
        {"code": "Seattle Benchmarking", "description": "Seattle Energy Benchmarking", "attributes": {"jurisdiction": "Seattle", "statute_citation": "SMC 22.920", "covered_threshold_sq_ft": 20000, "due_date_rule": "October 1", "penalty_rule": "Civil penalty"}},
        {"code": "Portland Benchmarking", "description": "Portland commercial building energy reporting", "attributes": {"jurisdiction": "Portland", "statute_citation": "PCC 17.104", "covered_threshold_sq_ft": 20000, "due_date_rule": "April 22", "penalty_rule": "Civil penalty"}},
        {"code": "Philadelphia Benchmarking", "description": "Philadelphia Building Energy Benchmarking", "attributes": {"jurisdiction": "Philadelphia", "statute_citation": "Bill No. 120428", "covered_threshold_sq_ft": 50000, "due_date_rule": "October 31", "penalty_rule": "Civil penalty"}},
    ],
    "data_request_statuses": [
        {"code": "Pending", "description": "Awaiting a response", "attributes": {}},
        {"code": "ResponseCreated", "description": "A response object has been created", "attributes": {}},
        {"code": "ResponsePreviewed", "description": "The response preview has been generated", "attributes": {}},
        {"code": "ResponseSent", "description": "The response has been sent", "attributes": {}},
        {"code": "Failed", "description": "Response generation failed", "attributes": {}},
        {"code": "Expired", "description": "The request expired unanswered", "attributes": {}},
    ],
    "data_response_statuses": [
        {"code": "Created", "description": "Response created", "attributes": {}},
        {"code": "PreviewGenerating", "description": "Preview in progress", "attributes": {}},
        {"code": "PreviewReady", "description": "Preview finished without errors", "attributes": {}},
        {"code": "PreviewFailed", "description": "Preview finished with validation errors", "attributes": {}},
        {"code": "Sent", "description": "Response transmitted", "attributes": {}},
    ],
    "notification_types": [
        {"code": "ConnectionAccepted", "description": "A connection request was accepted", "attributes": {}},
        {"code": "ConnectionRejected", "description": "A connection request was rejected", "attributes": {}},
        {"code": "Disconnected", "description": "The connection was removed", "attributes": {}},
        {"code": "PropertyUnshared", "description": "A property share was revoked", "attributes": {}},
        {"code": "MeterUnshared", "description": "A meter share was revoked", "attributes": {}},
        {"code": "ShareRequestExpired", "description": "A share request expired unanswered", "attributes": {}},
    ],
    "deadline_categories": [
        {"code": "LL84_FILING", "description": "Annual LL84 benchmarking submission", "attributes": {}},
        {"code": "LL84_QUARTERLY_FALLBACK", "description": "LL84 quarterly fallback deadline", "attributes": {}},
        {"code": "CERTIFICATION_RENEWAL", "description": "ENERGY STAR certification renewal", "attributes": {}},
        {"code": "VERIFICATION_REQUIRED", "description": "Professional verification required", "attributes": {}},
        {"code": "SHARE_REQUEST_RESPONSE", "description": "Pending connection/share request response", "attributes": {}},
        {"code": "DATA_RESPONSE_DUE", "description": "Customer data response due", "attributes": {}},
        {"code": "METER_DATA_GAP", "description": "Meter data gap inside the metric year", "attributes": {}},
    ],
}

PROPERTY_TYPE_TABLE: Dict[str, dict] = {
    row["code"]: row["attributes"] for row in REFERENCE_TABLES["property_types"]
}
METER_TYPE_TABLE: Dict[str, dict] = {
    row["code"]: row["attributes"] for row in REFERENCE_TABLES["meter_types"]
}
METRIC_NAME_TABLE: Dict[str, dict] = {
    row["code"]: row["attributes"] for row in REFERENCE_TABLES["metric_names"]
}
DESIGNATION_BY_ID: Dict[str, str] = {
    row["attributes"]["designation_type_id"]: row["code"]
    for row in REFERENCE_TABLES["professional_designations"]
}
DESIGNATION_BY_CODE: Dict[str, str] = {
    row["code"]: row["attributes"]["designation_type_id"]
    for row in REFERENCE_TABLES["professional_designations"]
}

NYC_JURISDICTION = "New York City"
NYC_STATUTE = "NYC Admin. Code \u00a728-309.4 (Local Law 84 of 2009)"
NYC_REGULATION = "NYC Admin. Code \u00a728-309.4"
LL84_THRESHOLD_SQ_FT = 25000.0


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def parse_date(value) -> Optional[date]:
    """Parse an ISO date (or ISO datetime) string into a date."""
    if value is None:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def month_end(year: int, month: int) -> date:
    """Return the last day of the given month."""
    return date(year, month, calendar.monthrange(year, month)[1])


def add_months(day: date, months: int) -> date:
    """Shift a date by a number of months, clamping the day of month."""
    total = day.month - 1 + months
    y = day.year + total // 12
    m = total % 12 + 1
    return date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def metric_window(year: int, month: int, months: int = 12):
    """Return the (start, end) dates of the metric year ending in year/month."""
    end = month_end(year, month)
    start = add_months(date(year, month, 1), -(months - 1))
    return start, end


def covered_months(recs, ws: date, we: date) -> int:
    """Count the calendar months of [ws, we] fully covered by the given intervals."""
    merged = []
    for s, e in sorted(recs):
        if merged and s <= merged[-1][1] + ONE_DAY:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    count = 0
    cur = date(ws.year, ws.month, 1)
    while cur <= we:
        last = month_end(cur.year, cur.month)
        for s, e in merged:
            if s <= cur and e >= last:
                count += 1
                break
        cur = add_months(cur, 1)
    return count


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Address(BaseModel):
    """A postal address."""
    address1: str = Field(default="", description="Street address line 1")
    city: str = Field(default="", description="City")
    postal_code: str = Field(default="", description="Postal code")
    state: str = Field(default="", description="State or province code")
    country: str = Field(default="US", description="Country code")


class GrossFloorArea(BaseModel):
    """Gross floor area with its unit."""
    value: float = Field(default=0.0, ge=0.0, description="Gross floor area value")
    units: str = Field(default="Square Feet", description="Square Feet or Square Meters")
    temporary: bool = Field(default=False, description="Whether the value is temporary")
    default: str = Field(default="N/A", description="Default flag supplied by the service")


class Audit(BaseModel):
    """Creation/update audit block."""
    created_by: str = Field(default="", description="Handle that created the record")
    created_by_account_id: str = Field(default="", description="Account id that created the record")
    created_date: str = Field(default="", description="Creation timestamp")
    last_updated_by: str = Field(default="", description="Handle that last updated the record")
    last_updated_by_account_id: str = Field(default="", description="Account id of the last update")
    last_updated_date: str = Field(default="", description="Last update timestamp")


class DateRange(BaseModel):
    """A date range used for gap/overlap reporting."""
    start_date: str = Field(default="", description="Range start date")
    end_date: str = Field(default="", description="Range end date")


class PrimaryContact(BaseModel):
    """The provider account's primary contact."""
    first_name: str = Field(default="", description="First name")
    last_name: str = Field(default="", description="Last name")
    email: str = Field(default="", description="Email address")
    phone: str = Field(default="", description="Telephone number")


class RateLimit(BaseModel):
    """Portfolio Manager Web Services rate limit."""
    calls_per_minute: int = Field(default=60, ge=0, description="Calls permitted per window")
    window_seconds: int = Field(default=60, ge=0, description="Length of the rate-limit window")
    retry_after_seconds: int = Field(default=60, ge=0, description="Seconds before retrying after a 429")


class PolicyWindows(BaseModel):
    """Every policy window the derived clocks are computed from."""
    ll84_filing_month_day: str = Field(default="05-01", description="Annual LL84 filing date (MM-DD)")
    ll84_quarterly_fallbacks: List[str] = Field(
        default_factory=lambda: ["08-01", "11-01", "02-01"],
        description="LL84 quarterly fallback dates (MM-DD)",
    )
    ll84_penalty_cents: int = Field(default=50000, ge=0, description="Penalty per missed deadline, in cents")
    ll84_annual_penalty_cap_cents: int = Field(default=200000, ge=0, description="Annual penalty cap, in cents")
    certification_valid_months: int = Field(default=12, ge=1, description="ENERGY STAR certification validity in months")
    min_score_for_certification: int = Field(default=75, ge=0, le=100, description="Minimum score for ENERGY STAR certification")
    min_eligible_gfa_pct: int = Field(default=75, ge=0, le=100, description="Minimum eligible GFA percentage")
    min_single_eligible_use_pct: int = Field(default=50, ge=0, le=100, description="Minimum single-use GFA percentage")
    min_weekly_operating_hours: int = Field(default=30, ge=0, description="Minimum weekly operating hours")
    min_gfa_sq_ft: int = Field(default=5000, ge=0, description="Fallback minimum gross floor area")
    share_request_response_days: int = Field(default=30, ge=1, description="Days allowed to answer a share request")
    data_response_grace_days: int = Field(default=5, ge=0, description="Grace days for a customer data response")
    metric_year_months: int = Field(default=12, ge=1, description="Months required in a metric year")


class ProviderAccount(BaseModel):
    """The authenticated Portfolio Manager account that owns the desk."""
    account_id: str = Field(default="87656", description="Numeric Portfolio Manager account id")
    username: str = Field(default="acme_school", description="Account login handle")
    organization: str = Field(default="Acme Benchmarking Services", description="Organisation display name")
    is_service_provider: bool = Field(default=True, description="True when the desk operates other parties' accounts")
    default_measurement_system: str = Field(default="EPA", description="EPA or METRIC")
    primary_contact: PrimaryContact = Field(default_factory=PrimaryContact, description="Primary contact block")
    base_uri: str = Field(default="https://portfoliomanager.energystar.gov/ws", description="Web services base URI")
    content_type: str = Field(default="application/xml", description="Only accepted request media type")
    rate_limit: RateLimit = Field(default_factory=RateLimit, description="Rate limit policy")
    today: str = Field(default="2026-04-20", description="Simulated current date (ISO-8601)")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Policy windows for every clock")


class CustomerShares(BaseModel):
    """Counts of what the customer currently shares with the desk."""
    property_count: int = Field(default=0, ge=0, description="Properties shared with the desk")
    meter_count: int = Field(default=0, ge=0, description="Meters shared with the desk")
    read_write_count: int = Field(default=0, ge=0, description="Shared records with Read Write access")
    read_count: int = Field(default=0, ge=0, description="Shared records with Read access")


class Customer(BaseModel):
    """A counterparty Portfolio Manager account."""
    account_id: str = Field(default="", description="Customer Portfolio Manager account id")
    username: str = Field(default="", description="Customer handle")
    organization: str = Field(default="", description="Customer organisation display name")
    connection_state: str = Field(default="None", description="None | Requested | Connected | Rejected | Disconnected")
    connection_requested_date: str = Field(default="", description="Date the connection request arrived")
    connection_response_date: str = Field(default="", description="Date the desk answered the request")
    response_note: str = Field(default="", description="Note recorded with the connection decision")
    shares: CustomerShares = Field(default_factory=CustomerShares, description="Current share counts")
    data_requests_open: int = Field(default=0, ge=0, description="Open inbound data requests")


class CustomField(BaseModel):
    """A custom field row."""
    name: str = Field(default="", description="Custom field name")
    value: str = Field(default="", description="Custom field value")


class PropertyInfo(BaseModel):
    """The property block embedded in a pending share request."""
    name: str = Field(default="", description="Property name")
    address: Address = Field(default_factory=Address, description="Property address")
    number_of_buildings: int = Field(default=0, ge=0, description="Number of buildings; 0 means single building")
    construction_status: str = Field(default="Existing", description="Construction status")
    primary_function: str = Field(default="", description="GFA-dominant property type")
    year_built: int = Field(default=0, description="Year built")
    gross_floor_area: GrossFloorArea = Field(default_factory=GrossFloorArea, description="Gross floor area")
    occupancy_percentage: int = Field(default=0, ge=0, le=100, description="Occupancy percentage")
    is_federal_property: bool = Field(default=False, description="Federal property flag")
    notes: str = Field(default="", description="Free-text notes")


class ExchangeRequest(BaseModel):
    """One inbound connection, property-share or meter-share request."""
    request_id: str = Field(default="", description="Environment request id")
    kind: str = Field(default="Connection", description="Connection | PropertyShare | MeterShare")
    account_id: str = Field(default="", description="Requesting customer account id")
    username: str = Field(default="", description="Requesting customer handle")
    property_id: str = Field(default="", description="Property the request concerns")
    meter_id: str = Field(default="", description="Meter the request concerns")
    access_level: str = Field(default="Read Write", description="Read Write | Read")
    property_info: Optional[PropertyInfo] = Field(default=None, description="Embedded property block for share requests")
    custom_field_list: List[CustomField] = Field(default_factory=list, description="Custom field rows")
    audit: Audit = Field(default_factory=Audit, description="Request audit block")
    share_audit: Audit = Field(default_factory=Audit, description="Share audit block")
    requested_date: str = Field(default="", description="Date the request was raised")
    response_due_date: str = Field(default="", description="requested_date plus the share response window")
    status: str = Field(default="Pending", description="Pending | Accepted | Rejected | Expired")
    response_note: str = Field(default="", description="Note recorded with the desk decision")


class ShareEntry(BaseModel):
    """An account the property or meter is shared with."""
    account_id: str = Field(default="", description="Shared-with account id")
    access_level: str = Field(default="Read", description="Read Write | Read")
    share_audit: Audit = Field(default_factory=Audit, description="Share audit block")


class MetricSummary(BaseModel):
    """The cached metric summary of a property."""
    period_ending_date: Optional[str] = Field(default=None, description="Period ending date of the metrics")
    energy_star_score: Optional[int] = Field(default=None, ge=0, le=100, description="ENERGY STAR score, null when unavailable")
    site_eui: Optional[float] = Field(default=None, description="Site energy use intensity")
    source_eui: Optional[float] = Field(default=None, description="Source energy use intensity")
    total_ghg_emissions: Optional[float] = Field(default=None, description="Total GHG emissions")
    score_blockers: List[str] = Field(default_factory=list, description="Blocker codes explaining a missing score")


class Ordinance(BaseModel):
    """The ordinance state driving the LL84 filing clock."""
    jurisdiction: str = Field(default="New York City", description="Jurisdiction name")
    covered: bool = Field(default=False, description="Whether the building is covered by the ordinance")
    compliance_year: int = Field(default=2025, description="Compliance year this state describes")
    filing_status: str = Field(default="NotFiled", description="NotFiled | Filed | Late | Violation")
    last_filed_date: Optional[str] = Field(default=None, description="Date of the last filing")
    penalty_cents_accrued: int = Field(default=0, ge=0, description="Accrued penalty in cents")
    audit_due_date: Optional[str] = Field(default=None, description="LL87 energy audit due date")
    retro_commissioning_due_date: Optional[str] = Field(default=None, description="LL87 retro-commissioning due date")


class Property(BaseModel):
    """The building record."""
    property_id: str = Field(default="", description="Portfolio Manager property id")
    account_id: str = Field(default="", description="Data Administrator account id")
    username: str = Field(default="", description="Data Administrator handle")
    access_level: str = Field(default="None", description="Read Write | Read | None for the desk")
    name: str = Field(default="", description="Property name")
    address: Address = Field(default_factory=Address, description="Property address")
    number_of_buildings: int = Field(default=0, ge=0, description="0 means a single building")
    construction_status: str = Field(default="Existing", description="Construction status")
    primary_function: str = Field(default="", description="GFA-dominant property type")
    year_built: int = Field(default=0, description="Year built")
    gross_floor_area: GrossFloorArea = Field(default_factory=GrossFloorArea, description="Gross floor area")
    occupancy_percentage: int = Field(default=0, ge=0, le=100, description="Occupancy percentage")
    is_federal_property: bool = Field(default=False, description="Federal property flag")
    notes: str = Field(default="", description="Free-text notes carried in CDATA")
    audit: Audit = Field(default_factory=Audit, description="Property audit block")
    custom_field_list: List[CustomField] = Field(default_factory=list, description="Custom field rows")
    shares: List[ShareEntry] = Field(default_factory=list, description="Accounts this property is shared with")
    metric_summary: MetricSummary = Field(default_factory=MetricSummary, description="Cached metric summary")
    ordinance: Ordinance = Field(default_factory=Ordinance, description="Ordinance state")
    verification_recorded: bool = Field(default=False, description="Whether a verified professional sign-off is on file")


class PropertyUse(BaseModel):
    """Per-use operational data that gates score eligibility."""
    use_id: str = Field(default="", description="Use key (property id plus use type)")
    property_id: str = Field(default="", description="Owning property")
    use_type: str = Field(default="", description="A property_types reference code")
    gross_floor_area: GrossFloorArea = Field(default_factory=GrossFloorArea, description="Gross floor area of this use")
    weekly_operating_hours: float = Field(default=0.0, ge=0.0, description="Weekly operating hours of this use")
    number_of_workers: float = Field(default=0.0, ge=0.0, description="Workers on the main shift")
    number_of_computers: float = Field(default=0.0, ge=0.0, description="Personal computers")
    number_of_beds: int = Field(default=0, ge=0, description="Staffed beds (hospitals)")
    number_of_units: int = Field(default=0, ge=0, description="Dwelling units (multifamily)")
    number_of_seats: int = Field(default=0, ge=0, description="Seats (religious worship)")
    number_of_rooms: int = Field(default=0, ge=0, description="Rooms (residence halls and barracks)")
    percent_heated: float = Field(default=0.0, ge=0.0, le=100.0, description="Percent of the use that is heated")
    percent_cooled: float = Field(default=0.0, ge=0.0, le=100.0, description="Percent of the use that is cooled")
    percent_that_can_be_heated: float = Field(default=0.0, ge=0.0, le=100.0, description="Percent that can be heated")
    percent_that_can_be_cooled: float = Field(default=0.0, ge=0.0, le=100.0, description="Percent that can be cooled")


class Coverage(BaseModel):
    """Derived coverage of a meter inside the metric year window."""
    months_covered: int = Field(default=0, ge=0, description="Calendar months fully covered")
    gaps: List[DateRange] = Field(default_factory=list, description="Uncovered ranges in the metric year")
    overlaps: List[DateRange] = Field(default_factory=list, description="Overlapping billing ranges")
    estimated_count: int = Field(default=0, ge=0, description="Records flagged as estimated")


class Meter(BaseModel):
    """A utility meter or delivered-fuel account at a property."""
    meter_id: str = Field(default="", description="Portfolio Manager meter id")
    property_id: str = Field(default="", description="Property the meter belongs to")
    meter_type: str = Field(default="", description="A meter_types reference code")
    meter_name: str = Field(default="", description="Meter display name")
    unit_of_measure: str = Field(default="", description="Unit consumption writes must use")
    metered: bool = Field(default=True, description="True for utility-metered fuels")
    in_use: bool = Field(default=True, description="Whether the meter counts toward the metric year")
    meter_start_date: Optional[str] = Field(default=None, description="Meter start date")
    meter_stop_date: Optional[str] = Field(default=None, description="Meter stop date")
    first_bill_date: Optional[str] = Field(default=None, description="First bill date in the coverage window")
    last_bill_date: Optional[str] = Field(default=None, description="Last bill date in the coverage window")
    access_level: str = Field(default="None", description="Read Write | Read | None for the desk")
    shared_by_account_id: str = Field(default="", description="Customer that shared the meter")
    coverage: Coverage = Field(default_factory=Coverage, description="Derived coverage block")


class DemandTracking(BaseModel):
    """Demand tracking block, only valid on electric grid-purchase meters."""
    demand: float = Field(default=0.0, ge=0.0, description="Billed demand")
    demand_cost: float = Field(default=0.0, ge=0.0, description="Billed demand cost")


class MeterConsumption(BaseModel):
    """One billing-period consumption record."""
    consumption_data_id: int = Field(default=0, ge=0, description="Consumption data id")
    meter_id: str = Field(default="", description="Owning meter")
    usage: float = Field(default=0.0, ge=0.0, description="Consumption for the period")
    usage_units: str = Field(default="", description="Unit the usage is expressed in")
    start_date: str = Field(default="", description="Billing period start date")
    end_date: str = Field(default="", description="Billing period end date")
    estimated_value: bool = Field(default=False, description="True when the reading is estimated")
    cost: Optional[float] = Field(default=None, ge=0.0, description="Optional period cost")
    demand_tracking: Optional[DemandTracking] = Field(default=None, description="Optional demand block")
    audit: Audit = Field(default_factory=Audit, description="Consumption audit block")


class MetricEntry(BaseModel):
    """One metric in a property metrics payload."""
    name: str = Field(default="", description="Metric identifier")
    data_type: str = Field(default="numeric", description="numeric | string")
    uom: Optional[str] = Field(default=None, description="Unit of measure, null when unitless")
    value: Optional[float] = Field(default=None, description="Metric value, null when not calculable")


class MetricResult(BaseModel):
    """The computed metrics for a property and a period ending date."""
    result_id: str = Field(default="", description="Result key (property id plus year-month)")
    property_id: str = Field(default="", description="Property the metrics belong to")
    month: int = Field(default=12, ge=1, le=12, description="Period ending month")
    year: int = Field(default=2025, description="Period ending year")
    measurement_system: str = Field(default="EPA", description="EPA | METRIC")
    metrics: List[MetricEntry] = Field(default_factory=list, description="Metric rows")
    score_available: bool = Field(default=False, description="False when score is nil")


class ScoreBlocker(BaseModel):
    """A dated explanation of why a property has no score."""
    property_id: str = Field(default="", description="Property the blocker belongs to")
    blocker_code: str = Field(default="", description="A score_blockers reference code")
    description: str = Field(default="", description="Human-readable explanation")
    requirement_type: str = Field(default="EnergyUse", description="PropertyType | EnergyUse | UseDetail | Size | Operations")
    metric_year: str = Field(default="", description="Metric year the blocker applies to")


class ProfessionalDesignation(BaseModel):
    """A verifier designation with its licences."""
    designation_type_id: str = Field(default="", description="Designation type id")
    designation_type: str = Field(default="", description="Designation type name")
    licenses: List[str] = Field(default_factory=list, description="Licence numbers")


class VerificationRecord(BaseModel):
    """The professional verification block kept under a property."""
    property_id: str = Field(default="", description="Property the verification belongs to")
    verified: bool = Field(default=False, description="Whether the professional verification was performed")
    verification_date: str = Field(default="", description="Date of verification")
    verifier_name: str = Field(default="", description="Name of the licensed professional")
    company_name: str = Field(default="", description="Firm the verifier belongs to")
    professional_designations: List[ProfessionalDesignation] = Field(default_factory=list, description="Designations and licences")
    associated_energy_audit: bool = Field(default=False, description="Whether an associated energy audit exists")
    audit_conducted_date: Optional[str] = Field(default=None, description="Date of the associated audit")


class Certification(BaseModel):
    """The ENERGY STAR building certification ledger row."""
    certification_id: str = Field(default="", description="Certification id")
    property_id: str = Field(default="", description="Certified property")
    period_ending_date: str = Field(default="", description="Metric year the awarded score belongs to")
    score: int = Field(default=0, ge=0, le=100, description="Awarded score on the 1-100 scale")
    status: str = Field(default="NotEligible", description="NotEligible | Eligible | Applied | Awarded | Denied | Expired")
    applied_date: str = Field(default="", description="Application date")
    awarded_date: str = Field(default="", description="Award date")
    certified_to: str = Field(default="", description="awarded_date plus the validity window")
    renewal_due_date: str = Field(default="", description="Equals certified_to")
    verified_by: str = Field(default="", description="Verifier name plus designation")
    denial_reasons: List[str] = Field(default_factory=list, description="Reasons recorded on a denial")


class DataRequest(BaseModel):
    """An inbound customer request for a set of properties' data."""
    data_request_id: str = Field(default="", description="Request id")
    customer_id: str = Field(default="", description="Requesting customer account id")
    customer_name: str = Field(default="", description="Requesting customer display name")
    template_id: str = Field(default="", description="Report template the request is built on")
    report_name: str = Field(default="", description="Report name")
    property_ids: List[str] = Field(default_factory=list, description="Properties covered by the request")
    requested_date: str = Field(default="", description="Date the request was raised")
    due_date: str = Field(default="", description="Date by which the response is due")
    status: str = Field(default="Pending", description="Pending | ResponseCreated | ResponsePreviewed | ResponseSent | Failed | Expired")
    response_id: Optional[str] = Field(default=None, description="Response created against this request")


class DataResponse(BaseModel):
    """The desk's outbound response to a data request."""
    data_response_id: str = Field(default="", description="Response id")
    customer_id: str = Field(default="", description="Customer the response is addressed to")
    data_request_id: str = Field(default="", description="Request being answered")
    property_ids: List[str] = Field(default_factory=list, description="Properties selected for the response")
    status: str = Field(default="Created", description="Created | PreviewGenerating | PreviewReady | PreviewFailed | Sent")
    preview_generated_date: Optional[str] = Field(default=None, description="When the preview finished")
    sent_date: Optional[str] = Field(default=None, description="When the response was transmitted")
    error_count: int = Field(default=0, ge=0, description="Validation errors found in the preview")
    receipt_available: bool = Field(default=False, description="Whether a send receipt exists")


class ExchangeNotification(BaseModel):
    """A disconnect/unshare event ledger row."""
    notification_id: str = Field(default="", description="Notification id")
    notification_type: str = Field(default="", description="A notification_types reference code")
    account_id: str = Field(default="", description="Counterparty account the event concerns")
    username: str = Field(default="", description="Counterparty handle")
    property_id: str = Field(default="", description="Property concerned")
    meter_id: str = Field(default="", description="Meter concerned")
    created_date: str = Field(default="", description="When the event occurred")
    read: bool = Field(default=False, description="Set true by a clear=true listing")


class ReportedMetrics(BaseModel):
    """The metrics reported in a benchmarking submission."""
    energy_star_score: Optional[int] = Field(default=None, ge=0, le=100, description="Reported ENERGY STAR score")
    site_eui: Optional[float] = Field(default=None, description="Reported site EUI")
    source_eui: Optional[float] = Field(default=None, description="Reported source EUI")
    total_ghg_emissions: Optional[float] = Field(default=None, description="Reported total GHG emissions")
    total_water_use: Optional[float] = Field(default=None, description="Reported total water use")


class BenchmarkingSubmission(BaseModel):
    """The jurisdiction filing for one property and compliance year."""
    submission_id: str = Field(default="", description="Submission id")
    property_id: str = Field(default="", description="Filed property")
    property_name: str = Field(default="", description="Filed property name")
    jurisdiction: str = Field(default="New York City", description="Jurisdiction")
    statute: str = Field(default=NYC_STATUTE, description="Statutory citation")
    compliance_year: int = Field(default=2025, description="Calendar year benchmarked")
    filing_type: str = Field(default="Annual", description="Annual | QuarterlyFallback | Amendment")
    period_ending_date: str = Field(default="", description="YYYY-12-31 of the compliance year")
    due_date: str = Field(default="", description="Effective statutory due date")
    filed_date: str = Field(default="", description="Date the desk filed")
    days_late: int = Field(default=0, ge=0, description="Days past the statutory May 1 deadline")
    on_time: bool = Field(default=True, description="Whether the filing met the statutory deadline")
    status: str = Field(default="Filed", description="Draft | Filed | FiledLateAsQuarterly | Violation | Amended")
    water_included: bool = Field(default=False, description="Whether water consumption was reported")
    reported_metrics: ReportedMetrics = Field(default_factory=ReportedMetrics, description="Reported metrics")
    data_quality_flag: str = Field(default="Complete", description="Complete | EstimatedDataPresent | GapInData")
    confirmation_number: str = Field(default="", description="Jurisdiction confirmation number")
    penalty_cents_accrued: int = Field(default=0, ge=0, description="Penalty accrued, in cents")
    revision_of: Optional[str] = Field(default=None, description="Superseded submission id on an amendment")


class Counters(BaseModel):
    """Deterministic id counters owned by the runtime."""
    consumption_data: int = Field(default=953, ge=0, description="Next meter consumption data id")
    exchange_request: int = Field(default=6, ge=0, description="Next exchange request sequence number")
    data_request: int = Field(default=1009, ge=0, description="Next data request sequence number")
    certification: int = Field(default=2, ge=0, description="Next certification sequence number")
    data_response: int = Field(default=2201, ge=0, description="Next data response sequence number")
    notification: int = Field(default=1, ge=0, description="Next notification sequence number")
    submission: int = Field(default=2, ge=0, description="Next submission sequence number")


# ---------------------------------------------------------------------------
# Seed fixtures
# ---------------------------------------------------------------------------

def _audit_block(created_by: str = "vaschools",
                 account: str = "68023",
                 created: str = "2025-01-15T09:00:00-05:00") -> Audit:
    return Audit(created_by=created_by, created_by_account_id=account, created_date=created,
                 last_updated_by=created_by, last_updated_by_account_id=account,
                 last_updated_date=created)


def _consumption_series(meter_id: str, unit: str, usage: float, first_id: int,
                        months=(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12),
                        estimated_months=(), cost: Optional[float] = None,
                        year: int = 2025) -> Dict[str, MeterConsumption]:
    out: Dict[str, MeterConsumption] = {}
    cid = first_id
    for m in range(1, 13):
        if m not in months:
            continue
        start = date(year, m, 1)
        end = month_end(year, m)
        out[str(cid)] = MeterConsumption(
            consumption_data_id=cid,
            meter_id=meter_id,
            usage=usage,
            usage_units=unit,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            estimated_value=m in estimated_months,
            cost=cost,
            demand_tracking=None,
            audit=_audit_block(),
        )
        cid += 1
    return out


def _seed_provider_account() -> ProviderAccount:
    return ProviderAccount()


def _seed_counters() -> Counters:
    return Counters()


def _seed_customers() -> Dict[str, Customer]:
    return {
        "68023": Customer(
            account_id="68023", username="vaschools", organization="VA Schools",
            connection_state="Requested", connection_requested_date="2026-03-25",
            connection_response_date="", response_note="",
            shares=CustomerShares(), data_requests_open=0,
        ),
        "11111": Customer(
            account_id="11111", username="midtownmgmt", organization="Midtown Management",
            connection_state="Connected", connection_requested_date="2025-11-10",
            connection_response_date="2025-11-12", response_note="Your connection request has been verified and accepted.",
            shares=CustomerShares(property_count=1, meter_count=0, read_write_count=1, read_count=0),
            data_requests_open=2,
        ),
    }


def _broadway_property_info() -> PropertyInfo:
    return PropertyInfo(
        name="Broadway Elementary",
        address=Address(address1="91 Broadway Street", city="Arlington", postal_code="20221",
                        state="VA", country="US"),
        number_of_buildings=0,
        construction_status="Existing",
        primary_function="Office",
        year_built=2000,
        gross_floor_area=GrossFloorArea(value=10000.0, units="Square Feet", temporary=False, default="N/A"),
        occupancy_percentage=90,
        is_federal_property=False,
        notes="Permit license > 5 years old.",
    )


def _seed_exchange_requests() -> Dict[str, ExchangeRequest]:
    return {
        "REQ-0001": ExchangeRequest(
            request_id="REQ-0001", kind="Connection", account_id="68023", username="vaschools",
            requested_date="2026-03-25", response_due_date="2026-04-24", status="Pending",
            audit=_audit_block("vaschools", "68023", "2026-03-25T08:15:00-04:00"),
        ),
        "REQ-0002": ExchangeRequest(
            request_id="REQ-0002", kind="PropertyShare", account_id="68023", username="vaschools",
            property_id="3635611", access_level="Read Write",
            property_info=_broadway_property_info(),
            custom_field_list=[CustomField(name="Lot Number", value="987")],
            audit=_audit_block("vaschools", "68023", "2012-08-02T18:32:24-04:00"),
            share_audit=_audit_block("acme_school", "87656", "2014-12-03T11:29:54-05:00"),
            requested_date="2026-03-25", response_due_date="2026-04-24", status="Pending",
        ),
        "REQ-0003": ExchangeRequest(
            request_id="REQ-0003", kind="PropertyShare", account_id="11111", username="midtownmgmt",
            property_id="3635620", access_level="Read Write",
            property_info=PropertyInfo(
                name="Midtown Tower",
                address=Address(address1="350 Fifth Avenue", city="New York", postal_code="10118",
                                state="NY", country="US"),
                number_of_buildings=0, construction_status="Existing", primary_function="Office",
                year_built=1985,
                gross_floor_area=GrossFloorArea(value=120000.0, units="Square Feet"),
                occupancy_percentage=95, is_federal_property=False, notes="Tenant submetering in place.",
            ),
            custom_field_list=[CustomField(name="Block", value="835")],
            audit=_audit_block("midtownmgmt", "11111", "2026-04-05T10:00:00-04:00"),
            share_audit=_audit_block("midtownmgmt", "11111", "2026-04-05T10:00:00-04:00"),
            requested_date="2026-04-05", response_due_date="2026-05-05", status="Pending",
        ),
        "REQ-0004": ExchangeRequest(
            request_id="REQ-0004", kind="PropertyShare", account_id="11111", username="midtownmgmt",
            property_id="3635630", access_level="Read",
            property_info=PropertyInfo(
                name="Riverside Warehouse",
                address=Address(address1="12 Riverside Drive", city="New York", postal_code="10024",
                                state="NY", country="US"),
                number_of_buildings=0, construction_status="Existing", primary_function="Warehouse",
                year_built=1998,
                gross_floor_area=GrossFloorArea(value=60000.0, units="Square Feet"),
                occupancy_percentage=88, is_federal_property=False, notes="Cold storage tenant.",
            ),
            custom_field_list=[],
            audit=_audit_block("midtownmgmt", "11111", "2026-04-05T10:05:00-04:00"),
            share_audit=_audit_block("midtownmgmt", "11111", "2026-04-05T10:05:00-04:00"),
            requested_date="2026-04-05", response_due_date="2026-05-05", status="Pending",
        ),
        "REQ-0005": ExchangeRequest(
            request_id="REQ-0005", kind="MeterShare", account_id="11111", username="midtownmgmt",
            meter_id="9006", access_level="Read Write",
            custom_field_list=[],
            audit=_audit_block("midtownmgmt", "11111", "2026-02-15T09:00:00-05:00"),
            share_audit=_audit_block("midtownmgmt", "11111", "2026-02-15T09:00:00-05:00"),
            requested_date="2026-02-15", response_due_date="2026-03-17", status="Pending",
        ),
    }


def _seed_properties() -> Dict[str, Property]:
    return {
        "3635611": Property(
            property_id="3635611", account_id="68023", username="vaschools", access_level="None",
            name="Broadway Elementary",
            address=Address(address1="91 Broadway Street", city="Arlington", postal_code="20221",
                            state="VA", country="US"),
            number_of_buildings=0, construction_status="Existing", primary_function="Office",
            year_built=2000,
            gross_floor_area=GrossFloorArea(value=10000.0, units="Square Feet"),
            occupancy_percentage=90, is_federal_property=False,
            notes="Permit license > 5 years old.",
            audit=_audit_block("vaschools", "68023", "2012-08-02T18:32:24-04:00"),
            custom_field_list=[CustomField(name="Lot Number", value="987")],
            shares=[],
            metric_summary=MetricSummary(
                period_ending_date="2025-12-31",
                score_blockers=["INSUFFICIENT_FULL_MONTHS_OF_DATA", "NO_DELIVERED_FUEL_DELIVERY",
                                "WEEKLY_OPERATING_HOURS_BELOW_MINIMUM"],
            ),
            ordinance=Ordinance(jurisdiction=NYC_JURISDICTION, covered=False, compliance_year=2025,
                                filing_status="NotFiled", last_filed_date=None,
                                penalty_cents_accrued=0,
                                audit_due_date="2028-08-02",
                                retro_commissioning_due_date="2028-08-02"),
            verification_recorded=False,
        ),
        "3635620": Property(
            property_id="3635620", account_id="11111", username="midtownmgmt", access_level="None",
            name="Midtown Tower",
            address=Address(address1="350 Fifth Avenue", city="New York", postal_code="10118",
                            state="NY", country="US"),
            number_of_buildings=0, construction_status="Existing", primary_function="Office",
            year_built=1985,
            gross_floor_area=GrossFloorArea(value=120000.0, units="Square Feet"),
            occupancy_percentage=95, is_federal_property=False,
            notes="Core-and-shell tower with tenant submetering.",
            audit=_audit_block("midtownmgmt", "11111", "2019-05-02T09:00:00-04:00"),
            custom_field_list=[CustomField(name="Block", value="835")],
            shares=[],
            metric_summary=MetricSummary(period_ending_date=None, score_blockers=[]),
            ordinance=Ordinance(jurisdiction=NYC_JURISDICTION, covered=True, compliance_year=2025,
                                filing_status="NotFiled", last_filed_date=None,
                                penalty_cents_accrued=0,
                                audit_due_date="2027-06-30",
                                retro_commissioning_due_date="2027-06-30"),
            verification_recorded=False,
        ),
        "3635630": Property(
            property_id="3635630", account_id="11111", username="midtownmgmt", access_level="None",
            name="Riverside Warehouse",
            address=Address(address1="12 Riverside Drive", city="New York", postal_code="10024",
                            state="NY", country="US"),
            number_of_buildings=0, construction_status="Existing", primary_function="Warehouse",
            year_built=1998,
            gross_floor_area=GrossFloorArea(value=60000.0, units="Square Feet"),
            occupancy_percentage=88, is_federal_property=False,
            notes="Cold storage tenant occupies half of the building.",
            audit=_audit_block("midtownmgmt", "11111", "2020-07-14T09:00:00-04:00"),
            custom_field_list=[],
            shares=[],
            metric_summary=MetricSummary(period_ending_date=None, score_blockers=[]),
            ordinance=Ordinance(jurisdiction=NYC_JURISDICTION, covered=True, compliance_year=2025,
                                filing_status="NotFiled", last_filed_date=None,
                                penalty_cents_accrued=0,
                                audit_due_date="2029-07-14",
                                retro_commissioning_due_date="2029-07-14"),
            verification_recorded=False,
        ),
        "3635645": Property(
            property_id="3635645", account_id="11111", username="midtownmgmt", access_level="Read Write",
            name="Harborview Lofts",
            address=Address(address1="500 Harborview Terrace", city="New York", postal_code="10036",
                            state="NY", country="US"),
            number_of_buildings=0, construction_status="Existing",
            primary_function="Multifamily Housing",
            year_built=2005,
            gross_floor_area=GrossFloorArea(value=55000.0, units="Square Feet"),
            occupancy_percentage=92, is_federal_property=False,
            notes="Shared with the desk under a standing Read Write share.",
            audit=_audit_block("midtownmgmt", "11111", "2021-03-04T09:00:00-05:00"),
            custom_field_list=[],
            shares=[ShareEntry(account_id="87656", access_level="Read Write",
                               share_audit=_audit_block("acme_school", "87656", "2021-03-05T09:00:00-05:00"))],
            metric_summary=MetricSummary(
                period_ending_date="2024-12-31", energy_star_score=76, site_eui=44.7,
                source_eui=99.3, total_ghg_emissions=196.4,
                score_blockers=[],
            ),
            ordinance=Ordinance(jurisdiction=NYC_JURISDICTION, covered=True, compliance_year=2025,
                                filing_status="NotFiled", last_filed_date="2025-05-12",
                                penalty_cents_accrued=50000,
                                audit_due_date="2028-06-15",
                                retro_commissioning_due_date="2028-06-15"),
            verification_recorded=False,
        ),
    }


def _seed_property_uses() -> Dict[str, PropertyUse]:
    uses = [
        PropertyUse(
            use_id="3635611:Office", property_id="3635611", use_type="Office",
            gross_floor_area=GrossFloorArea(value=10000.0, units="Square Feet"),
            weekly_operating_hours=24.0, number_of_workers=40.0, number_of_computers=60.0,
            number_of_beds=0, number_of_units=0, number_of_seats=0, number_of_rooms=0,
            percent_heated=100.0, percent_cooled=95.0,
            percent_that_can_be_heated=100.0, percent_that_can_be_cooled=100.0,
        ),
        PropertyUse(
            use_id="3635620:Office", property_id="3635620", use_type="Office",
            gross_floor_area=GrossFloorArea(value=120000.0, units="Square Feet"),
            weekly_operating_hours=60.0, number_of_workers=500.0, number_of_computers=800.0,
            number_of_beds=0, number_of_units=0, number_of_seats=0, number_of_rooms=0,
            percent_heated=100.0, percent_cooled=100.0,
            percent_that_can_be_heated=100.0, percent_that_can_be_cooled=100.0,
        ),
        PropertyUse(
            use_id="3635630:Non-Refrigerated Warehouse", property_id="3635630",
            use_type="Non-Refrigerated Warehouse",
            gross_floor_area=GrossFloorArea(value=60000.0, units="Square Feet"),
            weekly_operating_hours=50.0, number_of_workers=12.0, number_of_computers=0.0,
            number_of_beds=0, number_of_units=0, number_of_seats=0, number_of_rooms=0,
            percent_heated=90.0, percent_cooled=20.0,
            percent_that_can_be_heated=100.0, percent_that_can_be_cooled=100.0,
        ),
        PropertyUse(
            use_id="3635645:Multifamily Housing", property_id="3635645",
            use_type="Multifamily Housing",
            gross_floor_area=GrossFloorArea(value=55000.0, units="Square Feet"),
            weekly_operating_hours=40.0, number_of_workers=3.0, number_of_computers=0.0,
            number_of_beds=0, number_of_units=60, number_of_seats=0, number_of_rooms=0,
            percent_heated=100.0, percent_cooled=100.0,
            percent_that_can_be_heated=100.0, percent_that_can_be_cooled=100.0,
        ),
    ]
    return {u.use_id: u for u in uses}


def _seed_meters() -> Dict[str, Meter]:
    meters = [
        Meter(meter_id="9001", property_id="3635611", meter_type="Electric - Grid Purchase",
              meter_name="Broadway Elementary Electric", unit_of_measure="kWh", metered=True,
              in_use=True, meter_start_date="2015-01-01", meter_stop_date=None,
              first_bill_date="2025-01-01", last_bill_date="2025-12-31",
              access_level="None", shared_by_account_id="68023"),
        Meter(meter_id="9005", property_id="3635611", meter_type="Natural Gas",
              meter_name="Broadway Elementary Gas", unit_of_measure="therms", metered=False,
              in_use=True, meter_start_date="2015-01-01", meter_stop_date=None,
              first_bill_date=None, last_bill_date=None,
              access_level="None", shared_by_account_id="68023"),
        Meter(meter_id="9002", property_id="3635620", meter_type="Electric - Grid Purchase",
              meter_name="Midtown Tower Electric", unit_of_measure="kWh", metered=True,
              in_use=True, meter_start_date="1985-06-01", meter_stop_date=None,
              first_bill_date="2025-01-01", last_bill_date="2025-12-31",
              access_level="None", shared_by_account_id="11111"),
        Meter(meter_id="9003", property_id="3635620", meter_type="Natural Gas",
              meter_name="Midtown Tower Gas", unit_of_measure="therms", metered=True,
              in_use=True, meter_start_date="1985-06-01", meter_stop_date=None,
              first_bill_date="2025-01-01", last_bill_date="2025-12-31",
              access_level="None", shared_by_account_id="11111"),
        Meter(meter_id="9004", property_id="3635620", meter_type="Water",
              meter_name="Midtown Tower Water", unit_of_measure="Gallons", metered=True,
              in_use=True, meter_start_date="1985-06-01", meter_stop_date=None,
              first_bill_date="2025-01-01", last_bill_date="2025-12-31",
              access_level="None", shared_by_account_id="11111"),
        Meter(meter_id="9006", property_id="3635630", meter_type="Electric - Grid Purchase",
              meter_name="Riverside Warehouse Electric", unit_of_measure="kWh", metered=True,
              in_use=True, meter_start_date="2010-01-01", meter_stop_date=None,
              first_bill_date=None, last_bill_date=None,
              access_level="None", shared_by_account_id="11111"),
        Meter(meter_id="9007", property_id="3635630", meter_type="Water",
              meter_name="Riverside Warehouse Water", unit_of_measure="Gallons", metered=True,
              in_use=False, meter_start_date="2010-01-01", meter_stop_date=None,
              first_bill_date=None, last_bill_date=None,
              access_level="None", shared_by_account_id="11111"),
        Meter(meter_id="9008", property_id="3635645", meter_type="Electric - Grid Purchase",
              meter_name="Harborview Lofts Electric", unit_of_measure="kWh", metered=True,
              in_use=True, meter_start_date="2005-09-01", meter_stop_date=None,
              first_bill_date="2025-01-01", last_bill_date="2025-12-31",
              access_level="Read Write", shared_by_account_id="11111"),
    ]
    return {m.meter_id: m for m in meters}


def _seed_meter_consumption() -> dict:
    records: Dict[str, MeterConsumption] = {}
    ws, we = metric_window(2025, 12)
    # Broadway Elementary: November is missing.
    records.update(_consumption_series("9001", "kWh", 18000.0, 711,
                                       months=(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12),
                                       estimated_months=(3, 7), cost=2700.0))
    # Midtown Tower: a complete metric year.
    records.update(_consumption_series("9002", "kWh", 120000.0, 801, cost=21600.0))
    records.update(_consumption_series("9003", "therms", 4000.0, 901, cost=4200.0))
    records.update(_consumption_series("9004", "Gallons", 400000.0, 921, cost=3800.0))
    # Harborview Lofts: complete 2025 electricity.
    records.update(_consumption_series("9008", "kWh", 60000.0, 941, cost=10800.0))
    return records


def _seed_meter_consumption_records() -> Dict[str, MeterConsumption]:
    return _seed_meter_consumption()


def _seed_meters_with_coverage() -> Dict[str, Meter]:
    meters = _seed_meters()
    records = _seed_meter_consumption_records()
    ws, we = metric_window(2025, 12)
    for mid, meter in meters.items():
        recs = sorted(
            [(parse_date(r.start_date), parse_date(r.end_date)) for r in records.values() if r.meter_id == mid]
        )
        est = sum(1 for r in records.values() if r.meter_id == mid and r.estimated_value)
        in_window = [(s, e) for s, e in recs if s is not None and e is not None and s >= ws and e <= we]
        meter.coverage = _build_coverage(in_window, ws, we, meter.metered, est)
        if in_window:
            meter.first_bill_date = min(s for s, _ in in_window).isoformat()
            meter.last_bill_date = max(e for _, e in in_window).isoformat()
    return meters


def _build_coverage(recs, ws: date, we: date, metered: bool, estimated_count: int) -> Coverage:
    """Derive the coverage block from the consumption intervals inside the window."""
    recs = sorted(recs)
    gaps: List[DateRange] = []
    overlaps: List[DateRange] = []
    if metered:
        if not recs:
            gaps.append(DateRange(start_date=ws.isoformat(), end_date=we.isoformat()))
        else:
            if recs[0][0] > ws:
                gaps.append(DateRange(start_date=ws.isoformat(),
                                      end_date=(recs[0][0] - ONE_DAY).isoformat()))
            current_end = recs[0][1]
            for s, e in recs[1:]:
                if s <= current_end:
                    overlaps.append(DateRange(start_date=s.isoformat(),
                                              end_date=min(current_end, e).isoformat()))
                    current_end = max(current_end, e)
                else:
                    if s > current_end + ONE_DAY:
                        gaps.append(DateRange(start_date=(current_end + ONE_DAY).isoformat(),
                                              end_date=(s - ONE_DAY).isoformat()))
                    current_end = e
            if current_end < we:
                gaps.append(DateRange(start_date=(current_end + ONE_DAY).isoformat(),
                                      end_date=we.isoformat()))
        months = covered_months(recs, ws, we)
    else:
        months = len({(s.year, s.month) for s, _ in recs})
    return Coverage(months_covered=months, gaps=gaps, overlaps=overlaps,
                    estimated_count=estimated_count)


def _seed_metric_results() -> Dict[str, MetricResult]:
    key = "3635645:2024-12"
    return {
        key: MetricResult(
            result_id=key, property_id="3635645", month=12, year=2024, measurement_system="EPA",
            metrics=[
                MetricEntry(name="score", data_type="numeric", uom=None, value=76.0),
                MetricEntry(name="siteTotal", data_type="numeric", uom="kBtu", value=2456640.0),
                MetricEntry(name="sourceTotal", data_type="numeric", uom="kBtu", value=5464032.0),
                MetricEntry(name="siteEUI", data_type="numeric", uom="kBtu/ft\u00b2", value=44.7),
                MetricEntry(name="sourceEUI", data_type="numeric", uom="kBtu/ft\u00b2", value=99.3),
                MetricEntry(name="totalGHGEmissions", data_type="numeric", uom="Metric Tons CO2e",
                            value=196.4),
            ],
            score_available=True,
        )
    }


def _seed_verifications() -> Dict[str, VerificationRecord]:
    return {}


def _seed_certifications() -> Dict[str, Certification]:
    return {
        "CERT-2024-001": Certification(
            certification_id="CERT-2024-001", property_id="3635645",
            period_ending_date="2023-12-31", score=78, status="Expired",
            applied_date="2024-06-15", awarded_date="2024-06-15",
            certified_to="2025-06-15", renewal_due_date="2025-06-15",
            verified_by="Dana Whitfield, Licensed Professional Engineer (PE)",
            denial_reasons=[],
        )
    }


def _seed_data_requests() -> Dict[str, DataRequest]:
    return {
        "DR-1007": DataRequest(
            data_request_id="DR-1007", customer_id="11111", customer_name="Midtown Management",
            template_id="TPL-3", report_name="2025 Energy Summary",
            property_ids=["3635620"], requested_date="2026-04-01", due_date="2026-04-25",
            status="Pending", response_id=None,
        ),
        "DR-1008": DataRequest(
            data_request_id="DR-1008", customer_id="11111", customer_name="Midtown Management",
            template_id="TPL-7", report_name="Broadway Elementary Benchmarking Detail",
            property_ids=["3635611"], requested_date="2026-04-08", due_date="2026-04-18",
            status="Pending", response_id=None,
        ),
    }


def _seed_data_responses() -> Dict[str, DataResponse]:
    return {}


def _seed_notifications() -> Dict[str, ExchangeNotification]:
    return {}


def _seed_submissions() -> Dict[str, BenchmarkingSubmission]:
    return {
        "LL84-2024-0001": BenchmarkingSubmission(
            submission_id="LL84-2024-0001", property_id="3635645",
            property_name="Harborview Lofts", jurisdiction=NYC_JURISDICTION, statute=NYC_STATUTE,
            compliance_year=2024, filing_type="QuarterlyFallback", period_ending_date="2024-12-31",
            due_date="2025-08-01", filed_date="2025-05-12", days_late=11, on_time=False,
            status="FiledLateAsQuarterly", water_included=False,
            reported_metrics=ReportedMetrics(energy_star_score=76, site_eui=44.7, source_eui=99.3,
                                             total_ghg_emissions=196.4, total_water_use=0.0),
            data_quality_flag="EstimatedDataPresent",
            confirmation_number="NYC-2025-5645-01", penalty_cents_accrued=50000, revision_of=None,
        )
    }


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------

class BuildingPortfolioState(BaseModel):
    """Complete state of the benchmarking desk."""
    current_time: str = Field(default="2026-04-20T00:00:00Z",
                              description="Current time as an ISO-8601 string")
    provider_account: ProviderAccount = Field(default_factory=_seed_provider_account,
                                              description="The authenticated Portfolio Manager account")
    counters: Counters = Field(default_factory=_seed_counters, description="Deterministic id counters")
    customers: Dict[str, Customer] = Field(default_factory=_seed_customers,
                                           description="Counterparty accounts keyed by account id")
    exchange_requests: Dict[str, ExchangeRequest] = Field(default_factory=_seed_exchange_requests,
                                                          description="Inbound connection/share requests keyed by request id")
    properties: Dict[str, Property] = Field(default_factory=_seed_properties,
                                            description="Properties keyed by property id")
    property_uses: Dict[str, PropertyUse] = Field(default_factory=_seed_property_uses,
                                                  description="Property uses keyed by use id")
    meters: Dict[str, Meter] = Field(default_factory=_seed_meters_with_coverage,
                                     description="Meters keyed by meter id")
    meter_consumption: Dict[str, MeterConsumption] = Field(default_factory=_seed_meter_consumption_records,
                                                           description="Consumption records keyed by consumption data id")
    metric_results: Dict[str, MetricResult] = Field(default_factory=_seed_metric_results,
                                                    description="Computed metric results keyed by property and period")
    verifications: Dict[str, VerificationRecord] = Field(default_factory=_seed_verifications,
                                                         description="Verification records keyed by property id")
    certifications: Dict[str, Certification] = Field(default_factory=_seed_certifications,
                                                     description="Certification ledger keyed by certification id")
    data_requests: Dict[str, DataRequest] = Field(default_factory=_seed_data_requests,
                                                  description="Inbound customer data requests keyed by request id")
    data_responses: Dict[str, DataResponse] = Field(default_factory=_seed_data_responses,
                                                    description="Outbound data responses keyed by response id")
    notifications: Dict[str, ExchangeNotification] = Field(default_factory=_seed_notifications,
                                                           description="Exchange notification ledger keyed by notification id")
    submissions: Dict[str, BenchmarkingSubmission] = Field(default_factory=_seed_submissions,
                                                           description="Benchmarking submissions keyed by submission id")


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

_COLLECTIONS = {
    "/customers": {"key": "account_id"},
    "/exchange_requests": {"key": "request_id", "counter": "/counters/exchange_request",
                           "counter_prefix": "REQ-"},
    "/properties": {"key": "property_id"},
    "/property_uses": {"key": "use_id"},
    "/meters": {"key": "meter_id"},
    "/meter_consumption": {"key": "consumption_data_id", "counter": "/counters/consumption_data"},
    "/metric_results": {"key": "result_id"},
    "/verifications": {"key": "property_id"},
    "/certifications": {"key": "certification_id", "counter": "/counters/certification",
                        "counter_prefix": "CERT-"},
    "/data_requests": {"key": "data_request_id", "counter": "/counters/data_request",
                       "counter_prefix": "DR-"},
    "/data_responses": {"key": "data_response_id", "counter": "/counters/data_response",
                        "counter_prefix": "DRESP-"},
    "/notifications": {"key": "notification_id", "counter": "/counters/notification",
                       "counter_prefix": "N-"},
    "/submissions": {"key": "submission_id", "counter": "/counters/submission",
                     "counter_prefix": "LL84-"},
}

_STATE_PATHS = [
    "/current_time", "/counters",
    "/provider_account", "/provider_account/*",
    "/customers", "/customers/*",
    "/exchange_requests", "/exchange_requests/*",
    "/properties", "/properties/*",
    "/property_uses", "/property_uses/*",
    "/meters", "/meters/*",
    "/meter_consumption", "/meter_consumption/*",
    "/metric_results", "/metric_results/*",
    "/verifications", "/verifications/*",
    "/certifications", "/certifications/*",
    "/data_requests", "/data_requests/*",
    "/data_responses", "/data_responses/*",
    "/notifications", "/notifications/*",
    "/submissions", "/submissions/*",
]

AUTHORING_POLICY = {
    "seed": list(_STATE_PATHS),
    "advance": list(_STATE_PATHS),
    "protected": [
        "/provider_account/account_id",
        "/provider_account/base_uri",
        "/provider_account/content_type",
        "/provider_account/policy_windows",
    ],
    "collections": _COLLECTIONS,
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate an authored state transition; raise ValueError when invalid."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}")

    before_pa = before.get("provider_account") or {}
    after_pa = after.get("provider_account") or {}
    for key in ("account_id", "base_uri", "content_type"):
        if before_pa.get(key) != after_pa.get(key):
            raise ValueError(f"provider_account.{key} is immutable")

    after_properties = after.get("properties") or {}
    after_meters = after.get("meters") or {}

    for meter_id, meter in after_meters.items():
        if meter.get("property_id") not in after_properties:
            raise ValueError(f"meter {meter_id} references an unknown property")
    for rec_id, rec in (after.get("meter_consumption") or {}).items():
        if rec.get("meter_id") not in after_meters:
            raise ValueError(f"meter consumption {rec_id} references an unknown meter")
    for use_id, use in (after.get("property_uses") or {}).items():
        if use.get("property_id") not in after_properties:
            raise ValueError(f"property use {use_id} references an unknown property")
    for result_id, res in (after.get("metric_results") or {}).items():
        if res.get("property_id") not in after_properties:
            raise ValueError(f"metric result {result_id} references an unknown property")
    for cert_id, cert in (after.get("certifications") or {}).items():
        if cert.get("property_id") not in after_properties:
            raise ValueError(f"certification {cert_id} references an unknown property")
        if cert.get("status") == "Awarded" and int(cert.get("score") or 0) < 75:
            raise ValueError(f"certification {cert_id} was awarded below the score threshold")
    for sub_id, sub in (after.get("submissions") or {}).items():
        if sub.get("property_id") not in after_properties:
            raise ValueError(f"submission {sub_id} references an unknown property")

    if mode == "advance":
        for sid, sub in (before.get("submissions") or {}).items():
            new = (after.get("submissions") or {}).get(sid)
            if new is None:
                raise ValueError(f"committed submission {sid} cannot be removed")
            for field in ("filed_date", "reported_metrics", "penalty_cents_accrued",
                          "compliance_year", "property_id", "period_ending_date"):
                if sub.get(field) != new.get(field):
                    raise ValueError(f"committed submission {sid} field {field} is immutable")
        for cid, cert in (before.get("certifications") or {}).items():
            new = (after.get("certifications") or {}).get(cid)
            if new is None:
                raise ValueError(f"certification {cid} cannot be removed")
            if cert.get("status") in ("Awarded", "Expired"):
                for field in ("awarded_date", "certified_to", "score", "property_id",
                              "period_ending_date"):
                    if cert.get(field) != new.get(field):
                        raise ValueError(f"certification {cid} field {field} is immutable")
        for sub_id, sub in (after.get("submissions") or {}).items():
            if sub.get("status") in ("Filed", "FiledLateAsQuarterly", "Violation", "Amended"):
                ped = sub.get("period_ending_date") or ""
                key = f"{sub.get('property_id')}:{ped[:7]}"
                if key not in (after.get("metric_results") or {}):
                    raise ValueError(f"submission {sub_id} has no computed metrics for {ped}")
    del before_pa  # only the identity copy is compared


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class BuildingPortfolioBenchmarkingDesk:
    """The benchmarking compliance desk environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = BuildingPortfolioState(**config)

    # -- private helpers ---------------------------------------------------

    @property
    def account_id(self) -> str:
        return self.config.provider_account.account_id

    @property
    def username(self) -> str:
        return self.config.provider_account.username

    def _windows(self) -> PolicyWindows:
        return self.config.provider_account.policy_windows

    def _today(self) -> date:
        return parse_date(self.config.provider_account.today) or date(2026, 4, 20)

    def _today_str(self) -> str:
        return self._today().isoformat()

    def _compliance_year(self) -> int:
        return self._today().year - 1

    def _stamp(self) -> str:
        self.config.current_time = f"{self._today_str()}T00:00:00Z"
        return self.config.current_time

    def _new_audit(self) -> Audit:
        return Audit(created_by=self.username, created_by_account_id=self.account_id,
                     created_date=self.config.current_time,
                     last_updated_by=self.username, last_updated_by_account_id=self.account_id,
                     last_updated_date=self.config.current_time)

    @staticmethod
    def _refuse(code: str, message: str, **extra) -> dict:
        out = {"error": code, "message": message}
        out.update(extra)
        return out

    @staticmethod
    def _envelope_error(code: str, message: str, **extra) -> dict:
        out = {"error": code, "message": message,
               "response": {"status": "Error", "code": "-200", "message": message}}
        out.update(extra)
        return out

    def _property(self, property_id: Optional[str]) -> Optional[Property]:
        if not property_id:
            return None
        return self.config.properties.get(property_id)

    def _meter(self, meter_id: Optional[str]) -> Optional[Meter]:
        if not meter_id:
            return None
        return self.config.meters.get(meter_id)

    def _records(self, meter_id: str) -> List[MeterConsumption]:
        rows = [r for r in self.config.meter_consumption.values() if r.meter_id == meter_id]
        return sorted(rows, key=lambda r: (r.start_date, r.end_date, r.consumption_data_id))

    def _records_in(self, meter_id: str, ws: date, we: date) -> List[MeterConsumption]:
        return [r for r in self._records(meter_id)
                if r.start_date >= ws.isoformat() and r.end_date <= we.isoformat()]

    def _refresh_meter_coverage(self, meter: Meter, ws: date, we: date) -> Coverage:
        all_recs = self._records(meter.meter_id)
        in_window = [(parse_date(r.start_date), parse_date(r.end_date)) for r in all_recs]
        in_window = [(s, e) for s, e in in_window if s is not None and e is not None
                     and s >= ws and e <= we]
        est = sum(1 for r in all_recs if r.estimated_value
                  and r.start_date >= ws.isoformat() and r.end_date <= we.isoformat())
        meter.coverage = _build_coverage(in_window, ws, we, meter.metered, est)
        if in_window:
            meter.first_bill_date = min(s for s, _ in in_window).isoformat()
            meter.last_bill_date = max(e for _, e in in_window).isoformat()
        else:
            meter.first_bill_date = None
            meter.last_bill_date = None
        return meter.coverage

    def _coverage_for(self, meter: Meter, ws: date, we: date) -> Coverage:
        all_recs = self._records(meter.meter_id)
        in_window = [(parse_date(r.start_date), parse_date(r.end_date)) for r in all_recs]
        in_window = [(s, e) for s, e in in_window if s is not None and e is not None
                     and s >= ws and e <= we]
        est = sum(1 for r in all_recs if r.estimated_value
                  and r.start_date >= ws.isoformat() and r.end_date <= we.isoformat())
        return _build_coverage(in_window, ws, we, meter.metered, est)

    @staticmethod
    def _sqft(area: GrossFloorArea) -> float:
        if area.units == "Square Meters":
            return area.value * 10.7639
        return area.value

    def _property_sqft(self, prop: Property) -> float:
        return self._sqft(prop.gross_floor_area)

    def _is_covered(self, prop: Property) -> bool:
        return self._property_sqft(prop) > LL84_THRESHOLD_SQ_FT

    def _in_use_meters(self, property_id: str) -> List[Meter]:
        return sorted(
            [m for m in self.config.meters.values()
             if m.property_id == property_id and m.in_use],
            key=lambda m: m.meter_id,
        )

    def _uses(self, property_id: str) -> List[PropertyUse]:
        return sorted(
            [u for u in self.config.property_uses.values() if u.property_id == property_id],
            key=lambda u: u.use_id,
        )

    def _meter_complete(self, meter: Meter, ws: date, we: date) -> bool:
        cov = self._coverage_for(meter, ws, we)
        if not meter.metered:
            return len(self._records_in(meter.meter_id, ws, we)) >= 1
        return (not cov.gaps) and (not cov.overlaps) and cov.months_covered >= self._windows().metric_year_months

    # -- blocker engine ----------------------------------------------------

    def _blocker(self, code: str, requirement_type: str, description: str,
                 property_id: str, year: int, month: int) -> dict:
        ws, we = metric_window(year, month)
        label = str(year) if month == 12 else f"{ws.isoformat()}..{we.isoformat()}"
        return {
            "property_id": property_id,
            "blocker_code": code,
            "requirement_type": requirement_type,
            "description": description,
            "metric_year": label,
        }

    def _score_blockers_for(self, prop: Property, year: int, month: int = 12) -> List[dict]:
        pid = prop.property_id
        ws, we = metric_window(year, month)
        blockers: List[dict] = []

        for meter in self._in_use_meters(pid):
            cov = self._coverage_for(meter, ws, we)
            records = self._records_in(meter.meter_id, ws, we)
            if meter.metered:
                if not records:
                    blockers.append(self._blocker(
                        "GAP_IN_METER_DATA", "EnergyUse",
                        f"No meter readings exist for {meter.meter_type} (meter {meter.meter_id}) "
                        f"in the {year} metric year.", pid, year, month))
                elif cov.gaps or cov.months_covered < self._windows().metric_year_months:
                    missing = ", ".join(f"{g.start_date}..{g.end_date}" for g in cov.gaps)
                    detail = f" (missing {missing})" if missing else ""
                    blockers.append(self._blocker(
                        "INSUFFICIENT_FULL_MONTHS_OF_DATA", "EnergyUse",
                        f"Twelve full calendar months of energy bill data for all fuels is required. "
                        f"{meter.meter_type} (meter {meter.meter_id}) covers {cov.months_covered} of "
                        f"{self._windows().metric_year_months} months{detail}.", pid, year, month))
                if cov.overlaps:
                    overlaps = ", ".join(f"{o.start_date}..{o.end_date}" for o in cov.overlaps)
                    blockers.append(self._blocker(
                        "OVERLAP_IN_METER_DATA", "EnergyUse",
                        f"Meter entries cannot include overlaps during the 12-month period. "
                        f"{meter.meter_type} (meter {meter.meter_id}) overlaps at {overlaps}.",
                        pid, year, month))
            elif not records:
                blockers.append(self._blocker(
                    "NO_DELIVERED_FUEL_DELIVERY", "EnergyUse",
                    f"Fuels that are delivered must have at least one delivery in a 12-month "
                    f"period. {meter.meter_type} (meter {meter.meter_id}) has no delivery in {year}.",
                    pid, year, month))

        if prop.occupancy_percentage == 0:
            blockers.append(self._blocker(
                "PROPERTY_OUT_OF_OPERATION", "Operations",
                f"{prop.name} is recorded at 0% occupancy and is treated as out of operation.",
                pid, year, month))

        water_meters = [m for m in self.config.meters.values()
                        if m.property_id == pid and m.meter_type == "Water"]
        for meter in sorted(water_meters, key=lambda m: m.meter_id):
            if not meter.in_use:
                blockers.append(self._blocker(
                    "WATER_METER_NOT_CONFIGURED", "EnergyUse",
                    f"Water meter {meter.meter_id} exists but is not configured in use, so water "
                    f"consumption cannot be reported.", pid, year, month))

        uses = self._uses(pid)
        if not uses:
            blockers.append(self._blocker(
                "NO_ELIGIBLE_PROPERTY_USE", "PropertyType",
                f"No property use details are recorded for {prop.name}, so a score cannot be "
                f"calculated.", pid, year, month))
        else:
            total_gfa = sum(self._sqft(u.gross_floor_area) for u in uses) or 1.0
            eligible = [u for u in uses
                        if PROPERTY_TYPE_TABLE.get(u.use_type, {}).get("eligible", False)]
            if not eligible:
                blockers.append(self._blocker(
                    "PROPERTY_TYPE_NOT_ELIGIBLE_FOR_SCORE", "PropertyType",
                    f"None of the recorded uses of {prop.name} is a score-eligible property type.",
                    pid, year, month))
            else:
                best = max(self._sqft(u.gross_floor_area) for u in eligible) / total_gfa * 100.0
                if best < self._windows().min_single_eligible_use_pct:
                    blockers.append(self._blocker(
                        "SINGLE_USE_GFA_BELOW_50_PCT", "PropertyType",
                        f"More than {self._windows().min_single_eligible_use_pct}% of gross floor "
                        f"area must be in a single score-eligible property type; the largest "
                        f"eligible use covers {best:.1f}%.", pid, year, month))
                eligible_pct = sum(self._sqft(u.gross_floor_area) for u in eligible) / total_gfa * 100.0
                if eligible_pct < self._windows().min_eligible_gfa_pct:
                    blockers.append(self._blocker(
                        "ELIGIBLE_GFA_BELOW_75_PCT", "PropertyType",
                        f"At least {self._windows().min_eligible_gfa_pct}% of gross floor area must "
                        f"be in score-eligible property types; {eligible_pct:.1f}% is.", pid, year, month))

                for use in eligible:
                    if use.use_type in EXEMPT_HOUR_TYPES:
                        continue
                    if use.weekly_operating_hours < self._windows().min_weekly_operating_hours:
                        blockers.append(self._blocker(
                            "WEEKLY_OPERATING_HOURS_BELOW_MINIMUM", "UseDetail",
                            f"All properties must have at least "
                            f"{self._windows().min_weekly_operating_hours} weekly operating hours; "
                            f"{use.use_type} use is recorded at {use.weekly_operating_hours:g}.",
                            pid, year, month))
                for use in eligible:
                    if use.use_type in WORKER_EXEMPT_TYPES:
                        continue
                    if use.number_of_workers < 1:
                        blockers.append(self._blocker(
                            "FEWER_THAN_ONE_WORKER", "UseDetail",
                            f"At least one worker on the main shift is required; {use.use_type} use "
                            f"is recorded with {use.number_of_workers:g} workers.", pid, year, month))
                for use in eligible:
                    detail_types = {
                        "Office": ("number_of_computers", 1, "personal computer"),
                        "Bank Branch": ("number_of_computers", 1, "personal computer"),
                        "Financial Office": ("number_of_computers", 1, "personal computer"),
                        "Courthouse": ("number_of_computers", 1, "personal computer"),
                        "Hospital": ("number_of_beds", 1, "staffed bed"),
                        "Multifamily Housing": ("number_of_units", 20, "dwelling unit"),
                        "Residence Hall/Dormitory": ("number_of_rooms", 5, "room"),
                        "Barracks": ("number_of_rooms", 5, "room"),
                    }
                    spec = detail_types.get(use.use_type)
                    if spec is None:
                        continue
                    field, minimum, label = spec
                    value = getattr(use, field)
                    if value < minimum:
                        blockers.append(self._blocker(
                            "NO_ELIGIBLE_PROPERTY_USE", "UseDetail",
                            f"{use.use_type} use requires at least {minimum} {label}(s); "
                            f"{value:g} recorded.", pid, year, month))
                for use in eligible:
                    if use.use_type == "Religious Worship Facility" and not (25 <= use.number_of_seats <= 4000):
                        blockers.append(self._blocker(
                            "NO_ELIGIBLE_PROPERTY_USE", "UseDetail",
                            f"Religious worship facilities require 25 to 4,000 seats; "
                            f"{use.number_of_seats} recorded.", pid, year, month))

                type_min = PROPERTY_TYPE_TABLE.get(prop.primary_function, {}).get("min_gfa_sq_ft")
                if type_min is None:
                    type_min = self._windows().min_gfa_sq_ft
                total_sqft = self._property_sqft(prop)
                if total_sqft < float(type_min):
                    blockers.append(self._blocker(
                        "GFA_BELOW_MINIMUM", "Size",
                        f"{prop.primary_function} requires at least {type_min:,.0f} gross square "
                        f"feet; {prop.name} records {total_sqft:,.0f}.", pid, year, month))

        if prop.number_of_buildings != 0 and prop.primary_function not in SINGLE_BUILDING_EXEMPT_TYPES:
            blockers.append(self._blocker(
                "NOT_A_SINGLE_BUILDING", "Operations",
                f"A property must be a single building to receive a score; {prop.name} records "
                f"{prop.number_of_buildings} buildings.", pid, year, month))

        return blockers

    # -- metric engine -----------------------------------------------------

    def _energy_summary(self, prop: Property, ws: date, we: date) -> dict:
        site_total = 0.0
        source_total = 0.0
        direct_ghg = 0.0
        indirect_ghg = 0.0
        energy_cost = 0.0
        water_total = 0.0
        electricity_use = 0.0
        natural_gas_use = 0.0
        for meter in self._in_use_meters(prop.property_id):
            records = self._records_in(meter.meter_id, ws, we)
            usage = sum(r.usage for r in records)
            energy_cost += sum(r.cost for r in records if r.cost is not None)
            if meter.meter_type == "Water":
                water_total += usage
                continue
            kbtu = usage * UNIT_TO_KBtu.get(meter.unit_of_measure, 0.0)
            site_total += kbtu
            source_total += kbtu * SOURCE_FACTORS.get(meter.meter_type, 1.05)
            ghg = kbtu * GHG_FACTORS.get(meter.meter_type, 0.0000531)
            if meter.meter_type == "Electric - Grid Purchase":
                indirect_ghg += ghg
                electricity_use += usage
            else:
                direct_ghg += ghg
                if meter.meter_type == "Natural Gas":
                    natural_gas_use += usage
        sqft = self._property_sqft(prop) or 1.0
        total_ghg = direct_ghg + indirect_ghg
        return {
            "site_total": site_total,
            "source_total": source_total,
            "direct_ghg": direct_ghg,
            "indirect_ghg": indirect_ghg,
            "total_ghg": total_ghg,
            "energy_cost": energy_cost,
            "water_total": water_total,
            "electricity_use": electricity_use,
            "natural_gas_use": natural_gas_use,
            "sqft": sqft,
            "site_eui": site_total / sqft,
            "source_eui": source_total / sqft,
            "ghg_intensity": total_ghg * 1000.0 / sqft,
            "water_eui": water_total / sqft,
        }

    def _score_from_eui(self, eui: float, primary_function: str) -> int:
        median = MEDIAN_EUI.get(primary_function, 90.0)
        ratio = eui / median if median else 1.0
        raw = 100.0 - 50.0 * (ratio - 0.5)
        return int(round(max(1.0, min(100.0, raw))))

    def _water_score(self, summary: dict) -> int:
        ratio = summary["water_eui"] / MEDIAN_WATER_EUI
        raw = 100.0 - 50.0 * (ratio - 0.5)
        return int(round(max(1.0, min(100.0, raw))))

    def _metric_entries(self, prop: Property, year: int, month: int, names: List[str],
                        measurement_system: str, summary: Optional[dict],
                        score: Optional[int], water_score: Optional[int]) -> List[MetricEntry]:
        entries: List[MetricEntry] = []
        metric_mode = measurement_system == "METRIC"
        for name in names:
            uom = METRIC_NAME_TABLE.get(name, {}).get("uom")
            value: Optional[float] = None
            if summary is not None:
                if name == "score":
                    value = float(score) if score is not None else None
                elif name == "siteTotal":
                    value = summary["site_total"]
                elif name == "sourceTotal":
                    value = summary["source_total"]
                elif name == "directGHGEmissions":
                    value = summary["direct_ghg"]
                elif name == "inDirectGHGEmissions":
                    value = summary["indirect_ghg"]
                elif name == "totalGHGEmissions":
                    value = summary["total_ghg"]
                elif name == "siteEUI":
                    value = summary["site_eui"] * (10.7639 if metric_mode else 1.0)
                    uom = "kBtu/m\u00b2" if metric_mode else uom
                elif name == "sourceEUI":
                    value = summary["source_eui"] * (10.7639 if metric_mode else 1.0)
                    uom = "kBtu/m\u00b2" if metric_mode else uom
                elif name == "weatherNormalizedSiteEUI":
                    value = summary["site_eui"] * 0.95 * (10.7639 if metric_mode else 1.0)
                    uom = "kBtu/m\u00b2" if metric_mode else uom
                elif name == "totalGHGEmissionsIntensity":
                    value = summary["ghg_intensity"] * (10.7639 if metric_mode else 1.0)
                    uom = "kgCO2e/m\u00b2" if metric_mode else uom
                elif name == "waterScore":
                    value = float(water_score) if water_score is not None else None
                elif name == "totalWaterUse":
                    value = summary["water_total"] * (3.78541 if metric_mode else 1.0)
                    uom = "Litres" if metric_mode else uom
                elif name == "waterUseIntensity":
                    value = summary["water_eui"] * (10.7639 if metric_mode else 1.0)
                    uom = "Litres/m\u00b2" if metric_mode else uom
                elif name == "electricityUse":
                    value = summary["electricity_use"]
                elif name == "naturalGasUse":
                    value = summary["natural_gas_use"]
                elif name == "energyCost":
                    value = summary["energy_cost"]
            entries.append(MetricEntry(name=name, data_type="numeric", uom=uom, value=value))
        return entries

    def _evaluate(self, prop: Property, year: int, month: int, measurement_system: str,
                  names: List[str]):
        """Compute the metrics payload, the blocker list and the score for a period."""
        windows = self._windows()
        ws, we = metric_window(year, month, windows.metric_year_months)
        blockers = self._score_blockers_for(prop, year, month)
        energy_codes = {"GAP_IN_METER_DATA", "INSUFFICIENT_FULL_MONTHS_OF_DATA",
                        "OVERLAP_IN_METER_DATA", "NO_DELIVERED_FUEL_DELIVERY"}
        energy_complete = all(b["blocker_code"] not in energy_codes for b in blockers)

        summary = self._energy_summary(prop, ws, we) if energy_complete else None
        score: Optional[int] = None
        water_score: Optional[int] = None
        if summary is not None and not blockers:
            score = self._score_from_eui(summary["site_eui"], prop.primary_function)
        if summary is not None:
            water_meters = [m for m in self.config.meters.values()
                            if m.property_id == prop.property_id and m.meter_type == "Water"
                            and m.in_use]
            if water_meters and all(
                    self._coverage_for(m, ws, we).months_covered >= windows.metric_year_months
                    for m in water_meters):
                water_score = self._water_score(summary)

        entries = self._metric_entries(prop, year, month, names, measurement_system,
                                       summary, score, water_score)
        return entries, blockers, score, summary, ws, we

    # -- ledger helpers ----------------------------------------------------

    def _add_notification(self, notification_type: str, account_id: str, username: str,
                          property_id: str = "", meter_id: str = "") -> ExchangeNotification:
        seq = self.config.counters.notification
        self.config.counters.notification = seq + 1
        nid = f"N-{seq:04d}"
        row = ExchangeNotification(
            notification_id=nid, notification_type=notification_type, account_id=account_id,
            username=username, property_id=property_id, meter_id=meter_id,
            created_date=self.config.current_time, read=False,
        )
        self.config.notifications[nid] = row
        return row

    def _refresh_customer_shares(self, account_id: str) -> None:
        customer = self.config.customers.get(account_id)
        if customer is None:
            return
        props = [p for p in self.config.properties.values() if p.account_id == account_id
                 and p.access_level != "None"]
        meters = [m for m in self.config.meters.values() if m.shared_by_account_id == account_id
                  and m.access_level != "None"]
        levels = [p.access_level for p in props] + [m.access_level for m in meters]
        customer.shares = CustomerShares(
            property_count=len(props),
            meter_count=len(meters),
            read_write_count=sum(1 for lvl in levels if lvl == "Read Write"),
            read_count=sum(1 for lvl in levels if lvl == "Read"),
        )
        customer.data_requests_open = sum(
            1 for r in self.config.data_requests.values()
            if r.customer_id == account_id and r.status in ("Pending", "ResponseCreated", "ResponsePreviewed")
        )

    def _rebuild_stored_result(self, prop: Property, result: MetricResult) -> None:
        """Recompute one stored metric result from the live meter and use data."""
        names = [entry.name for entry in result.metrics]
        entries, _blockers, score, _summary, _ws, _we = self._evaluate(
            prop, result.year, result.month, result.measurement_system, names)
        result.metrics = entries
        result.score_available = score is not None

    def _refresh_metric_summary(self, prop: Property) -> None:
        """Refresh the cached metric summary and the stored result of the compliance year.

        The stored MetricResult is recomputed from live data so that a coverage break, a use
        detail change or a repaired gap is reflected by every reader immediately.
        """
        year = self._compliance_year()
        for key in sorted(self.config.metric_results):
            stored = self.config.metric_results[key]
            if stored.property_id == prop.property_id and stored.year == year:
                self._rebuild_stored_result(prop, stored)
        blockers = self._score_blockers_for(prop, year, 12)
        key = f"{prop.property_id}:{year}-12"
        result = self.config.metric_results.get(key)
        if result is not None:
            values = {m.name: m.value for m in result.metrics}
            score = values.get("score")
            prop.metric_summary = MetricSummary(
                period_ending_date=month_end(year, 12).isoformat(),
                energy_star_score=int(score) if score is not None else None,
                site_eui=values.get("siteEUI"),
                source_eui=values.get("sourceEUI"),
                total_ghg_emissions=values.get("totalGHGEmissions"),
                score_blockers=[b["blocker_code"] for b in blockers],
            )
        else:
            prop.metric_summary.score_blockers = [b["blocker_code"] for b in blockers]

    def _submission_deadlines(self, compliance_year: int) -> List[date]:
        windows = self._windows()
        base_year = compliance_year + 1
        mm, dd = int(windows.ll84_filing_month_day[:2]), int(windows.ll84_filing_month_day[3:])
        out = [date(base_year, mm, dd)]
        for token in windows.ll84_quarterly_fallbacks:
            fmm, fdd = int(token[:2]), int(token[3:])
            year = base_year + 1 if fmm < mm else base_year
            out.append(date(year, fmm, fdd))
        return out

    def _ordinance_status(self, prop: Property, compliance_year: int) -> str:
        for sub in self.config.submissions.values():
            if sub.property_id == prop.property_id and sub.compliance_year == compliance_year:
                if sub.status in ("Filed", "Amended"):
                    return "Filed"
                if sub.status == "FiledLateAsQuarterly":
                    return "Late"
                if sub.status == "Violation":
                    return "Violation"
        if prop.ordinance.compliance_year == compliance_year:
            return prop.ordinance.filing_status
        return "NotFiled"

    def _submission_for(self, property_id: str, compliance_year: int) -> Optional[BenchmarkingSubmission]:
        for sub in sorted(self.config.submissions.values(), key=lambda s: s.submission_id):
            if sub.property_id == property_id and sub.compliance_year == compliance_year:
                return sub
        return None

    def _next_ll84_due(self, prop: Property, compliance_year: int) -> Optional[str]:
        if not self._is_covered(prop):
            return None
        if self._submission_for(prop.property_id, compliance_year) is not None:
            return None
        today = self._today()
        for deadline in self._submission_deadlines(compliance_year):
            if deadline >= today:
                return deadline.isoformat()
        return self._submission_deadlines(compliance_year)[-1].isoformat()

    def _open_obligation_count(self, prop: Property, compliance_year: int) -> int:
        count = 0
        if self._is_covered(prop) and self._submission_for(prop.property_id, compliance_year) is None:
            count += 1
        ws, we = metric_window(compliance_year, 12)
        if any(not self._meter_complete(m, ws, we) for m in self._in_use_meters(prop.property_id)):
            count += 1
        if prop.metric_summary.energy_star_score is None:
            count += 1
        return count

    def _monthly_blocks(self, rows: List[dict], page: Optional[int], link: str) -> dict:
        size = 20
        index = max(1, page or 1)
        start = (index - 1) * size
        chunk = rows[start:start + size]
        links = []
        if start + size < len(rows):
            links.append({"link_description": "next page",
                          "link": f"{link}?page={index + 1}",
                          "http_method": "GET"})
        return {"rows": chunk, "links": links, "total": len(rows)}

    def _response_validation_errors(self, response: DataResponse) -> List[dict]:
        """Deterministic preview validation of a data response."""
        errors: List[dict] = []
        year = self._compliance_year()
        ws, we = metric_window(year, 12)
        for property_id in sorted(response.property_ids):
            prop = self.config.properties.get(property_id)
            if prop is None:
                errors.append({"property_id": property_id, "property_name": "",
                               "field": "propertyId",
                               "message": f"Property {property_id} is not available to account {self.account_id}."})
                continue
            if prop.access_level == "None":
                errors.append({"property_id": property_id, "property_name": prop.name,
                               "field": "shareAccess",
                               "message": f"Property {property_id} is not shared with account {self.account_id}."})
                continue
            if prop.gross_floor_area.value <= 0:
                errors.append({"property_id": property_id, "property_name": prop.name,
                               "field": "grossFloorArea",
                               "message": "Gross floor area is required for the report template."})
            if not self._uses(property_id):
                errors.append({"property_id": property_id, "property_name": prop.name,
                               "field": "propertyUse",
                               "message": "Property use details are required for the report template."})
            for meter in self._in_use_meters(property_id):
                if not self._meter_complete(meter, ws, we):
                    errors.append({"property_id": property_id, "property_name": prop.name,
                                   "field": "meterData",
                                   "message": f"Meter {meter.meter_id} has incomplete data for the "
                                              f"{year} metric year."})
        return errors

    def _parse_demand(self, value) -> Optional[DemandTracking]:
        if value is None:
            return None
        if not isinstance(value, dict):
            raise ValueError("demand_tracking must be an object")
        if "demand" not in value or value.get("demand") is None:
            raise ValueError("demand_tracking.demand is required")
        try:
            demand = float(value.get("demand"))
            raw_cost = value.get("demand_cost")
            demand_cost = 0.0 if raw_cost is None else float(raw_cost)
        except (TypeError, ValueError):
            raise ValueError("demand_tracking values must be numeric")
        if demand < 0 or demand_cost < 0:
            raise ValueError("demand_tracking values must be non-negative")
        return DemandTracking(demand=demand, demand_cost=demand_cost)

    # -- 1. account discovery ---------------------------------------------

    @tool
    def get_provider_account(self) -> dict:
        """Return the authenticated Portfolio Manager account with its simulated date and policy windows.

        Returns:
            The provider account record including today and policy_windows.
        """
        return self.config.provider_account.model_dump()

    # -- 2. reference data -------------------------------------------------

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 50) -> dict:
        """Return controlled code lists used to validate every mutation.

        Args:
            table: Reference table name; null returns every table.
            query: Case-insensitive substring matched against code and description.
            limit: Maximum rows returned per table.

        Returns:
            The matching reference tables and their rows.
        """
        names = sorted(REFERENCE_TABLES) if table is None else [table]
        if table is not None and table not in REFERENCE_TABLES:
            return self._refuse("UNKNOWN_TABLE", f"No reference table named '{table}'.")
        max_rows = limit if isinstance(limit, int) and limit >= 0 else 50
        out = []
        for name in names:
            rows = []
            for row in REFERENCE_TABLES[name]:
                if query:
                    needle = str(query).lower()
                    haystack = f"{row['code']} {row['description']}".lower()
                    if needle not in haystack:
                        continue
                rows.append({"code": row["code"], "description": row["description"],
                             "attributes": dict(row["attributes"])})
                if len(rows) >= max_rows:
                    break
            out.append({"table": name, "rows": rows})
        return {"tables": out}

    # -- 3. property inventory --------------------------------------------

    @tool
    def list_properties(self, access_level: Optional[str] = None,
                        primary_function: Optional[str] = None,
                        ordinance_status: Optional[str] = None,
                        compliance_year: int = 2025, missing_score_only: bool = False,
                        overdue_only: bool = False, limit: int = 20,
                        cursor: Optional[str] = None) -> dict:
        """List the properties shared with the desk together with their compliance state.

        Args:
            access_level: Read Write or Read filter.
            primary_function: Filter on the GFA-dominant property type.
            ordinance_status: NotFiled, Filed, Late or Violation filter.
            compliance_year: Compliance year the ordinance state is reported for.
            missing_score_only: Return only properties whose ENERGY STAR score is null.
            overdue_only: Return only properties with an overdue obligation.
            limit: Page size.
            cursor: Opaque next-page cursor from a previous call.

        Returns:
            Property rows, the next cursor, the total count and the as_of date.
        """
        today = self._today()
        rows = []
        for prop in sorted(self.config.properties.values(), key=lambda p: p.property_id):
            if prop.access_level == "None":
                continue
            year = compliance_year if isinstance(compliance_year, int) else self._compliance_year()
            status = self._ordinance_status(prop, year)
            ws, we = metric_window(year, 12)
            metered = [m for m in self._in_use_meters(prop.property_id) if m.metered]
            if metered:
                coverage_months = min(self._coverage_for(m, ws, we).months_covered for m in metered)
            else:
                coverage_months = 0
            next_due = self._next_ll84_due(prop, year)
            row = {
                "property_id": prop.property_id,
                "name": prop.name,
                "primary_function": prop.primary_function,
                "access_level": prop.access_level,
                "gross_floor_area": {"value": prop.gross_floor_area.value,
                                     "units": prop.gross_floor_area.units},
                "compliance_year": year,
                "coverage_months": coverage_months,
                "score": prop.metric_summary.energy_star_score,
                "ordinance": {
                    "jurisdiction": prop.ordinance.jurisdiction,
                    "covered": self._is_covered(prop),
                    "filing_status": status,
                    "penalty_cents_accrued": prop.ordinance.penalty_cents_accrued,
                },
                "next_due": next_due,
                "open_obligation_count": self._open_obligation_count(prop, year),
            }
            if access_level is not None and prop.access_level != access_level:
                continue
            if primary_function is not None and prop.primary_function != primary_function:
                continue
            if ordinance_status is not None and status != ordinance_status:
                continue
            if missing_score_only and prop.metric_summary.energy_star_score is not None:
                continue
            if overdue_only and not (next_due is not None and parse_date(next_due) < today):
                continue
            rows.append(row)

        start = 0
        if cursor:
            try:
                start = max(0, int(cursor))
            except (TypeError, ValueError):
                start = 0
        size = limit if isinstance(limit, int) and limit > 0 else 20
        page = rows[start:start + size]
        next_cursor = str(start + size) if start + size < len(rows) else None
        return {"properties": page, "cursor": next_cursor, "total": len(rows),
                "as_of": self._today_str()}

    @tool
    def get_property(self, property_id: Optional[str] = None,
                     include_shares: bool = False) -> dict:
        """Read one complete property aggregate.

        Args:
            property_id: Property to read; from list_properties or list_pending_share_requests.
            include_shares: Include the shares list with access levels and share audit.

        Returns:
            The property with its uses, meters, metric summary, verification flag and ordinance.
        """
        prop = self._property(property_id)
        if prop is None:
            return self._refuse("PROPERTY_NOT_FOUND",
                                f"No property with id {property_id} is shared with this account.")
        if prop.access_level == "None":
            return self._refuse("PROPERTY_NOT_SHARED",
                                f"Property {prop.property_id} is not shared with account {self.account_id}.")
        year = self._compliance_year()
        ws, we = metric_window(year, 12)
        out = prop.model_dump()
        out["gross_floor_area"] = {"value": prop.gross_floor_area.value,
                                   "units": prop.gross_floor_area.units,
                                   "temporary": prop.gross_floor_area.temporary,
                                   "default": prop.gross_floor_area.default}
        out["property_uses"] = [u.model_dump() for u in self._uses(prop.property_id)]
        meters = []
        for meter in sorted(self.config.meters.values(), key=lambda m: m.meter_id):
            if meter.property_id != prop.property_id:
                continue
            cov = self._coverage_for(meter, ws, we)
            entry = meter.model_dump()
            entry["coverage"] = cov.model_dump()
            meters.append(entry)
        out["meters"] = meters
        out["verification_recorded"] = prop.verification_recorded
        out["ordinance"] = prop.ordinance.model_dump()
        out["ordinance"]["covered"] = self._is_covered(prop)
        if not include_shares:
            out.pop("shares", None)
        return out

    # -- 4. property use ---------------------------------------------------

    @tool
    def update_property_use(self, property_id: Optional[str] = None,
                            use_type: Optional[str] = None,
                            gross_floor_area: Optional[Dict[str, Union[str, int, float, bool]]] = None,
                            weekly_operating_hours: Optional[float] = None,
                            number_of_workers: Optional[float] = None,
                            number_of_computers: Optional[float] = None,
                            number_of_beds: Optional[int] = None,
                            number_of_units: Optional[int] = None,
                            number_of_seats: Optional[int] = None,
                            number_of_rooms: Optional[int] = None,
                            percent_heated: Optional[float] = None,
                            percent_cooled: Optional[float] = None,
                            percent_that_can_be_heated: Optional[float] = None,
                            percent_that_can_be_cooled: Optional[float] = None) -> dict:
        """Write the use details that gate score eligibility for one property use.

        Args:
            property_id: Property whose use is written.
            use_type: A property_types reference code.
            gross_floor_area: {value, units, temporary, default} of this use.
            weekly_operating_hours: Weekly operating hours; at least 30 unless the type is exempt.
            number_of_workers: Workers on the main shift.
            number_of_computers: Computers, required for offices and courthouses.
            number_of_beds: Staffed beds, required for hospitals.
            number_of_units: Dwelling units, required for multifamily (at least 20).
            number_of_seats: Seats, required for religious worship (25 to 4,000).
            number_of_rooms: Rooms, required for residence halls and barracks (at least 5).
            percent_heated: Percent of the use that is heated.
            percent_cooled: Percent of the use that is cooled.
            percent_that_can_be_heated: Percent of the use that can be heated.
            percent_that_can_be_cooled: Percent of the use that can be cooled.

        Returns:
            The stored use record with status Updated.
        """
        prop = self._property(property_id)
        if prop is None:
            return self._refuse("PROPERTY_NOT_FOUND",
                                f"No property with id {property_id} is shared with this account.")
        if prop.access_level == "None":
            return self._refuse("PROPERTY_NOT_SHARED",
                                f"Property {prop.property_id} is not shared with account {self.account_id}.")
        if prop.access_level != "Read Write":
            return self._refuse("READ_ONLY_ACCESS",
                                f"Write access to property {prop.property_id} is required to update "
                                f"property use details.")
        if not use_type or use_type not in PROPERTY_TYPE_TABLE:
            return self._refuse("UNKNOWN_USE_TYPE",
                                f"'{use_type}' is not a property_types reference value.")

        existing = self.config.property_uses.get(f"{prop.property_id}:{use_type}")
        if gross_floor_area is None:
            area = (existing.gross_floor_area if existing else
                    GrossFloorArea(value=prop.gross_floor_area.value, units=prop.gross_floor_area.units))
        else:
            if not isinstance(gross_floor_area, dict):
                return self._refuse("INVALID_USE_DETAIL", "gross_floor_area must be an object.")
            try:
                area = GrossFloorArea(
                    value=float(gross_floor_area.get("value", 0) or 0),
                    units=str(gross_floor_area.get("units") or "Square Feet"),
                    temporary=bool(gross_floor_area.get("temporary", False)),
                    default=str(gross_floor_area.get("default") or "N/A"),
                )
            except (TypeError, ValueError):
                return self._refuse("INVALID_USE_DETAIL", "gross_floor_area contains invalid values.")

        def pick(new_value, attr, fallback=0.0):
            if new_value is not None:
                return new_value
            if existing is not None:
                return getattr(existing, attr)
            return fallback

        hours = pick(weekly_operating_hours, "weekly_operating_hours")
        workers = pick(number_of_workers, "number_of_workers")
        computers = pick(number_of_computers, "number_of_computers")
        beds = pick(number_of_beds, "number_of_beds", 0)
        units = pick(number_of_units, "number_of_units", 0)
        seats = pick(number_of_seats, "number_of_seats", 0)
        rooms = pick(number_of_rooms, "number_of_rooms", 0)
        heated = pick(percent_heated, "percent_heated")
        cooled = pick(percent_cooled, "percent_cooled")
        can_heat = pick(percent_that_can_be_heated, "percent_that_can_be_heated")
        can_cool = pick(percent_that_can_be_cooled, "percent_that_can_be_cooled")

        for label, value in (("weekly_operating_hours", hours), ("number_of_workers", workers),
                             ("number_of_computers", computers), ("percent_heated", heated),
                             ("percent_cooled", cooled),
                             ("percent_that_can_be_heated", can_heat),
                             ("percent_that_can_be_cooled", can_cool)):
            try:
                float(value)
            except (TypeError, ValueError):
                return self._refuse("INVALID_USE_DETAIL", f"{label} must be numeric.")
        for label, value in (("number_of_beds", beds), ("number_of_units", units),
                             ("number_of_seats", seats), ("number_of_rooms", rooms)):
            if float(value) != int(float(value)):
                return self._refuse("INVALID_USE_DETAIL", f"{label} must be a whole number.")
        for label, value in (("percent_heated", heated), ("percent_cooled", cooled),
                             ("percent_that_can_be_heated", can_heat),
                             ("percent_that_can_be_cooled", can_cool)):
            if not 0 <= float(value) <= 100:
                return self._refuse("INVALID_USE_DETAIL", f"{label} must be between 0 and 100.")

        minimum_hours = self._windows().min_weekly_operating_hours
        if use_type not in EXEMPT_HOUR_TYPES and float(hours) < minimum_hours:
            return self._refuse(
                "OPERATING_HOURS_BELOW_MINIMUM",
                f"All properties must have at least {minimum_hours} weekly operating hours; "
                f"{use_type} use was recorded at {float(hours):g}.",
            )

        if use_type not in WORKER_EXEMPT_TYPES and float(workers) < 1:
            return self._refuse("INVALID_USE_DETAIL",
                                f"{use_type} use requires at least 1 worker on the main shift.")
        if use_type in ("Office", "Bank Branch", "Financial Office", "Courthouse") and float(computers) < 1:
            return self._refuse("INVALID_USE_DETAIL",
                                f"{use_type} use requires at least 1 personal computer.")
        if use_type == "Hospital" and int(beds) < 1:
            return self._refuse("INVALID_USE_DETAIL",
                                "Hospital use requires at least 1 set-up and staffed bed.")
        if use_type == "Multifamily Housing" and int(units) < 20:
            return self._refuse("INVALID_USE_DETAIL",
                                "Multifamily housing use requires at least 20 dwelling units.")
        if use_type in ("Residence Hall/Dormitory", "Barracks") and int(rooms) < 5:
            return self._refuse("INVALID_USE_DETAIL",
                                f"{use_type} use requires at least 5 rooms.")
        if use_type == "Religious Worship Facility" and not (25 <= int(seats) <= 4000):
            return self._refuse("INVALID_USE_DETAIL",
                                "Religious worship facilities require between 25 and 4,000 seats.")
        if area.value <= 0:
            return self._refuse("INVALID_USE_DETAIL", "gross_floor_area.value must be positive.")

        self._stamp()
        use_id = f"{prop.property_id}:{use_type}"
        use = PropertyUse(
            use_id=use_id, property_id=prop.property_id, use_type=use_type, gross_floor_area=area,
            weekly_operating_hours=float(hours), number_of_workers=float(workers),
            number_of_computers=float(computers), number_of_beds=int(beds),
            number_of_units=int(units), number_of_seats=int(seats), number_of_rooms=int(rooms),
            percent_heated=float(heated), percent_cooled=float(cooled),
            percent_that_can_be_heated=float(can_heat), percent_that_can_be_cooled=float(can_cool),
        )
        self.config.property_uses[use_id] = use
        self._refresh_metric_summary(prop)
        return {
            "property_id": prop.property_id,
            "use_type": use.use_type,
            "gross_floor_area": {"value": use.gross_floor_area.value,
                                 "units": use.gross_floor_area.units},
            "weekly_operating_hours": use.weekly_operating_hours,
            "number_of_workers": use.number_of_workers,
            "number_of_computers": use.number_of_computers,
            "status": "Updated",
        }

    # -- 5. metrics --------------------------------------------------------

    @tool
    def get_property_metrics(self, property_id: Optional[str] = None, year: Optional[int] = None,
                             month: Optional[int] = None,
                             metric_names: Optional[List[str]] = None,
                             measurement_system: str = "EPA") -> dict:
        """Compute and record the ENERGY STAR metrics for a property and a period ending date.

        Args:
            property_id: Property whose metrics are computed.
            year: Period ending year.
            month: Period ending month, 1-12.
            metric_names: metric_names codes to return, at most 10; null returns the default set.
            measurement_system: EPA or METRIC.

        Returns:
            The property metrics payload, score_available and any score blockers.
        """
        windows = self._windows()
        prop = self._property(property_id)
        if prop is None:
            return self._refuse("PROPERTY_NOT_FOUND",
                                f"No property with id {property_id} is shared with this account.")
        if prop.access_level == "None":
            return self._refuse("PROPERTY_NOT_SHARED",
                                f"Property {prop.property_id} is not shared with account {self.account_id}.")
        if measurement_system not in ("EPA", "METRIC"):
            return self._refuse("INVALID_MEASUREMENT_SYSTEM",
                                f"'{measurement_system}' is not a valid measurement system; use EPA or METRIC.")
        try:
            year = int(year)
            month = int(month)
        except (TypeError, ValueError):
            return self._refuse("INVALID_PERIOD", "year and month are required integers.")
        if not 1 <= month <= 12:
            return self._refuse("INVALID_PERIOD", "month must be between 1 and 12.")
        core_names = ["score", "siteTotal", "sourceTotal", "siteEUI", "sourceEUI",
                      "totalGHGEmissions", "totalWaterUse"]
        if isinstance(metric_names, str):
            metric_names = [metric_names]
        names = list(metric_names) if metric_names else ["score", "siteTotal", "sourceTotal",
                                                         "siteEUI", "sourceEUI",
                                                         "totalGHGEmissions"]
        if len(names) > 10:
            return self._refuse("TOO_MANY_METRICS",
                                "At most 10 metric identifiers may be requested per call.")
        unknown = [n for n in names if n not in METRIC_NAME_TABLE]
        if unknown:
            return self._refuse("UNKNOWN_METRIC",
                                f"Unknown metric identifier(s): {', '.join(sorted(unknown))}.")

        self._stamp()
        stored_names = names + [n for n in core_names if n not in names]
        stored_entries, blockers, score, _summary, ws, we = self._evaluate(
            prop, year, month, measurement_system, stored_names)
        entries = [e for e in stored_entries if e.name in names]
        result_id = f"{prop.property_id}:{year}-{month:02d}"
        result = MetricResult(
            result_id=result_id, property_id=prop.property_id, month=month, year=year,
            measurement_system=measurement_system, metrics=stored_entries,
            score_available=score is not None,
        )
        self.config.metric_results[result_id] = result

        values = {m.name: m.value for m in stored_entries}
        prop.metric_summary = MetricSummary(
            period_ending_date=month_end(year, month).isoformat(),
            energy_star_score=score,
            site_eui=values.get("siteEUI"),
            source_eui=values.get("sourceEUI"),
            total_ghg_emissions=values.get("totalGHGEmissions"),
            score_blockers=[b["blocker_code"] for b in blockers],
        )
        return {
            "property_metrics": {
                "property_id": prop.property_id,
                "month": month,
                "year": year,
                "measurement_system": measurement_system,
                "metrics": [e.model_dump() for e in entries],
            },
            "score_available": score is not None,
            "blockers": blockers,
        }

    @tool
    def list_score_blockers(self, property_id: Optional[str] = None, year: int = 2025) -> dict:
        """Explain why a property has no score so the exact data defect can be repaired.

        Args:
            property_id: Property to diagnose.
            year: Metric year to evaluate.

        Returns:
            The blocker rows for the metric year and whether a score is currently available.
        """
        prop = self._property(property_id)
        if prop is None:
            return self._refuse("PROPERTY_NOT_FOUND",
                                f"No property with id {property_id} is shared with this account.")
        if prop.access_level == "None":
            return self._refuse("PROPERTY_NOT_SHARED",
                                f"Property {prop.property_id} is not shared with account {self.account_id}.")
        metric_year = year if isinstance(year, int) else self._compliance_year()
        blockers = self._score_blockers_for(prop, metric_year, 12)
        return {"property_id": prop.property_id, "metric_year": str(metric_year),
                "score_available": not blockers, "blockers": blockers}

    # -- 6. meters and consumption ----------------------------------------

    @tool
    def list_meters(self, property_id: Optional[str] = None, meter_type: Optional[str] = None,
                    access_level: Optional[str] = None, min_coverage_months: Optional[int] = None,
                    limit: int = 50) -> dict:
        """List the meters shared with the desk and their data coverage.

        Args:
            property_id: Restrict to one property; null returns all shared meters.
            meter_type: meter_types code filter.
            access_level: Read Write or Read filter.
            min_coverage_months: Only meters covering at least this many months.
            limit: Maximum rows returned.

        Returns:
            Meter rows with their derived coverage block and the total count.
        """
        ws, we = metric_window(self._compliance_year(), 12)
        rows = []
        for meter in sorted(self.config.meters.values(), key=lambda m: m.meter_id):
            if meter.access_level == "None":
                continue
            if property_id is not None and meter.property_id != property_id:
                continue
            if meter_type is not None and meter.meter_type != meter_type:
                continue
            if access_level is not None and meter.access_level != access_level:
                continue
            cov = self._coverage_for(meter, ws, we)
            if min_coverage_months is not None and cov.months_covered < min_coverage_months:
                continue
            rows.append({
                "meter_id": meter.meter_id,
                "property_id": meter.property_id,
                "meter_type": meter.meter_type,
                "unit_of_measure": meter.unit_of_measure,
                "metered": meter.metered,
                "in_use": meter.in_use,
                "access_level": meter.access_level,
                "shared_by_account_id": meter.shared_by_account_id,
                "first_bill_date": meter.first_bill_date,
                "last_bill_date": meter.last_bill_date,
                "coverage": cov.model_dump(),
            })
        cap = limit if isinstance(limit, int) and limit > 0 else 50
        return {"meters": rows[:cap], "total": len(rows)}

    @tool
    def list_meter_consumption(self, meter_id: Optional[str] = None,
                               start_date: Optional[str] = None, end_date: Optional[str] = None,
                               estimated_only: bool = False, limit: int = 100) -> dict:
        """List the consumption records of a meter so gaps, overlaps and estimates can be found.

        Args:
            meter_id: Meter whose records are listed.
            start_date: Only records ending on or after this date.
            end_date: Only records starting on or before this date.
            estimated_only: Return only records with estimated_value true.
            limit: Maximum rows returned.

        Returns:
            The consumption records of the meter and the total count.
        """
        meter = self._meter(meter_id)
        if meter is None:
            return self._refuse("METER_NOT_FOUND", f"No meter with id {meter_id} exists.")
        if meter.access_level == "None":
            return self._refuse("METER_NOT_SHARED",
                                f"Meter {meter.meter_id} is not shared with account {self.account_id}.")
        rows = []
        for rec in self._records(meter.meter_id):
            if start_date is not None and rec.end_date < start_date:
                continue
            if end_date is not None and rec.start_date > end_date:
                continue
            if estimated_only and not rec.estimated_value:
                continue
            rows.append(rec.model_dump())
        cap = limit if isinstance(limit, int) and limit > 0 else 100
        return {"meter_id": meter.meter_id, "consumption_data": rows[:cap], "total": len(rows)}

    @tool
    def add_meter_consumption(self, meter_id: Optional[str] = None, usage: Optional[float] = None,
                              start_date: Optional[str] = None, end_date: Optional[str] = None,
                              estimated_value: bool = False, cost: Optional[float] = None,
                              demand_tracking: Optional[Dict[str, float]] = None) -> dict:
        """Load one billing period of consumption for a meter.

        Args:
            meter_id: Meter receiving the record; from list_meters.
            usage: Consumption for the period in the meter's unit of measure.
            start_date: Billing period start date.
            end_date: Billing period end date.
            estimated_value: True when the reading is estimated.
            cost: Optional cost for the period.
            demand_tracking: {demand, demand_cost}; only on Electric - Grid Purchase meters.

        Returns:
            The response envelope with the new consumption data id and the meter's coverage.
        """
        windows = self._windows()
        meter = self._meter(meter_id)
        if meter is None:
            return self._refuse("METER_NOT_FOUND", f"No meter with id {meter_id} exists.")
        if meter.access_level != "Read Write":
            return self._envelope_error(
                "READ_ONLY_ACCESS",
                "The corresponding meter must already be shared with you and you must have write "
                "access to the meter.")
        try:
            usage = float(usage)
        except (TypeError, ValueError):
            return self._envelope_error("INVALID_USAGE", "usage must be a number.")
        if usage < 0:
            return self._envelope_error("INVALID_USAGE", "usage must be non-negative.")
        start = parse_date(start_date)
        end = parse_date(end_date)
        if start is None or end is None:
            return self._envelope_error("INVALID_DATE_RANGE",
                                        "start_date and end_date must be ISO-8601 dates.")
        if end < start:
            return self._envelope_error("INVALID_DATE_RANGE",
                                        "end_date must be on or after start_date.")
        if start.year != end.year:
            return self._envelope_error(
                "INVALID_DATE_RANGE",
                "A consumption period must lie inside a single compliance year.")
        if cost is not None:
            try:
                cost = float(cost)
            except (TypeError, ValueError):
                return self._envelope_error("INVALID_COST", "cost must be a number.")
            if cost < 0:
                return self._envelope_error("INVALID_COST", "cost must be non-negative.")
        try:
            demand = self._parse_demand(demand_tracking)
        except ValueError as exc:
            return self._envelope_error("INVALID_DEMAND_TRACKING", str(exc))
        if demand is not None and meter.meter_type != "Electric - Grid Purchase":
            return self._envelope_error(
                "DEMAND_NOT_APPLICABLE_TO_METER_TYPE",
                f"Demand tracking is only allowed on Electric - Grid Purchase meters; meter "
                f"{meter.meter_id} is {meter.meter_type}.")

        for rec in self._records(meter.meter_id):
            if start.isoformat() <= rec.end_date and end.isoformat() >= rec.start_date:
                return self._envelope_error(
                    "PERIOD_OVERLAPS_EXISTING",
                    f"Meter entries cannot include gaps or overlaps during the 12-month period; "
                    f"{start.isoformat()}..{end.isoformat()} overlaps "
                    f"{rec.start_date}..{rec.end_date}.")

        self._stamp()
        seq = self.config.counters.consumption_data
        self.config.counters.consumption_data = seq + 1
        record = MeterConsumption(
            consumption_data_id=seq, meter_id=meter.meter_id, usage=usage,
            usage_units=meter.unit_of_measure, start_date=start.isoformat(), end_date=end.isoformat(),
            estimated_value=bool(estimated_value), cost=cost, demand_tracking=demand,
            audit=self._new_audit(),
        )
        self.config.meter_consumption[str(seq)] = record
        ws, we = metric_window(self._compliance_year(), 12)
        cov = self._refresh_meter_coverage(meter, ws, we)
        prop = self._property(meter.property_id)
        if prop is not None:
            self._refresh_metric_summary(prop)
        del windows
        return {
            "response": {
                "status": "Ok",
                "id": str(seq),
                "links": [{"http_method": "GET", "link": f"/meter/{meter.meter_id}/consumptionData",
                           "link_description": "This is the GET url for this Meter Consumption Data."}],
            },
            "coverage": cov.model_dump(),
        }

    @tool
    def update_meter_consumption(self, consumption_data_id: Optional[int] = None,
                                 usage: Optional[float] = None, start_date: Optional[str] = None,
                                 end_date: Optional[str] = None,
                                 estimated_value: Optional[bool] = None,
                                 cost: Optional[float] = None,
                                 demand_tracking: Optional[Dict[str, float]] = None) -> dict:
        """Correct one consumption record, or strip its cost and demand by omitting them.

        Args:
            consumption_data_id: Record to correct; from list_meter_consumption.
            usage: Corrected consumption value.
            start_date: Corrected period start.
            end_date: Corrected period end.
            estimated_value: Corrected estimated flag.
            cost: Cost to store; omit or send null to delete the stored cost.
            demand_tracking: {demand, demand_cost}; omit to remove demand from the record.

        Returns:
            The response envelope, whether cost and demand were removed, and the meter coverage.
        """
        try:
            key = str(int(consumption_data_id))
        except (TypeError, ValueError):
            return self._refuse("CONSUMPTION_NOT_FOUND",
                                f"No consumption data record with id {consumption_data_id} exists.")
        record = self.config.meter_consumption.get(key)
        if record is None:
            return self._refuse("CONSUMPTION_NOT_FOUND",
                                f"No consumption data record with id {consumption_data_id} exists.")
        meter = self._meter(record.meter_id)
        if meter is None:
            return self._refuse("METER_NOT_FOUND", f"No meter with id {record.meter_id} exists.")
        if meter.access_level != "Read Write":
            return self._envelope_error(
                "READ_ONLY_ACCESS",
                "The corresponding meter must already be shared with you and you must have write "
                "access to the meter.")

        new_start = parse_date(start_date) if start_date is not None else parse_date(record.start_date)
        new_end = parse_date(end_date) if end_date is not None else parse_date(record.end_date)
        if new_start is None or new_end is None:
            return self._envelope_error("INVALID_DATE_RANGE",
                                        "start_date and end_date must be ISO-8601 dates.")
        if new_end < new_start:
            return self._envelope_error("INVALID_DATE_RANGE",
                                        "end_date must be on or after start_date.")
        if new_start.year != new_end.year:
            return self._envelope_error(
                "INVALID_DATE_RANGE", "A consumption period must lie inside a single compliance year.")
        if cost is not None:
            try:
                cost = float(cost)
            except (TypeError, ValueError):
                return self._envelope_error("INVALID_COST", "cost must be a number.")
            if cost < 0:
                return self._envelope_error("INVALID_COST", "cost must be non-negative.")
        try:
            demand = self._parse_demand(demand_tracking)
        except ValueError as exc:
            return self._envelope_error("INVALID_DEMAND_TRACKING", str(exc))
        if demand is not None and meter.meter_type != "Electric - Grid Purchase":
            return self._envelope_error(
                "DEMAND_NOT_APPLICABLE_TO_METER_TYPE",
                f"Demand tracking is only allowed on Electric - Grid Purchase meters; meter "
                f"{meter.meter_id} is {meter.meter_type}.")
        for other in self._records(meter.meter_id):
            if other.consumption_data_id == record.consumption_data_id:
                continue
            if new_start.isoformat() <= other.end_date and new_end.isoformat() >= other.start_date:
                return self._envelope_error(
                    "PERIOD_OVERLAPS_EXISTING",
                    f"Meter entries cannot include gaps or overlaps during the 12-month period; "
                    f"{new_start.isoformat()}..{new_end.isoformat()} overlaps "
                    f"{other.start_date}..{other.end_date}.")

        self._stamp()
        cost_deleted = record.cost is not None and cost is None
        demand_removed = record.demand_tracking is not None and demand is None
        new_usage = record.usage
        if usage is not None:
            try:
                new_usage = float(usage)
            except (TypeError, ValueError):
                return self._envelope_error("INVALID_USAGE", "usage must be a number.")
            if new_usage < 0:
                return self._envelope_error("INVALID_USAGE", "usage must be non-negative.")
        record.usage = new_usage
        record.start_date = new_start.isoformat()
        record.end_date = new_end.isoformat()
        if estimated_value is not None:
            record.estimated_value = bool(estimated_value)
        record.cost = cost
        record.demand_tracking = demand
        record.audit.last_updated_by = self.username
        record.audit.last_updated_by_account_id = self.account_id
        record.audit.last_updated_date = self.config.current_time

        ws, we = metric_window(self._compliance_year(), 12)
        cov = self._refresh_meter_coverage(meter, ws, we)
        prop = self._property(meter.property_id)
        if prop is not None:
            self._refresh_metric_summary(prop)
        return {
            "response": {
                "status": "Ok",
                "id": str(record.consumption_data_id),
                "links": [{"http_method": "GET", "link": f"/meter/{meter.meter_id}/consumptionData",
                           "link_description": "This is the GET url for this Meter Consumption Data."}],
            },
            "cost_deleted": cost_deleted,
            "demand_removed": demand_removed,
            "coverage": cov.model_dump(),
        }

    # -- 7. connection / share exchange ------------------------------------

    @tool
    def list_pending_connection_requests(self, page: Optional[int] = None) -> dict:
        """List the pending inbound connection requests awaiting a desk decision.

        Args:
            page: Page number; null returns the first page of 20.

        Returns:
            The pending connection list with a next-page link when more rows exist.
        """
        rows = []
        for req in sorted(self.config.exchange_requests.values(), key=lambda r: r.request_id):
            if req.kind != "Connection" or req.status != "Pending":
                continue
            customer = self.config.customers.get(req.account_id)
            rows.append({
                "request_id": req.request_id,
                "account_id": req.account_id,
                "username": req.username,
                "organization": customer.organization if customer else "",
                "requested_date": req.requested_date,
                "response_due_date": req.response_due_date,
                "status": req.status,
            })
        block = self._monthly_blocks(rows, page, "/connect/account/pending/list")
        return {"pending_list": {"connection": block["rows"], "links": block["links"],
                                 "total": block["total"]}}

    @tool
    def respond_to_connection_request(self, account_id: Optional[str] = None,
                                      action: Optional[str] = None,
                                      note: Optional[str] = None) -> dict:
        """Accept or reject a pending inbound connection request.

        Args:
            account_id: Customer account to answer; from list_pending_connection_requests.
            action: Accept or Reject.
            note: Optional note stored on the customer and echoed in the notification.

        Returns:
            The response envelope and the resulting customer connection state.
        """
        if action not in ("Accept", "Reject"):
            return self._refuse("INVALID_ACTION", "action must be 'Accept' or 'Reject'.")
        request = None
        for req in sorted(self.config.exchange_requests.values(), key=lambda r: r.request_id):
            if (req.kind == "Connection" and req.account_id == account_id and req.status == "Pending"):
                request = req
                break
        if request is None:
            return self._refuse("CONNECTION_REQUEST_NOT_FOUND",
                                f"No pending connection request exists for account {account_id}.")
        customer = self.config.customers.get(account_id)
        if customer is None:
            customer = Customer(account_id=account_id, username=request.username,
                                organization=request.username,
                                connection_requested_date=request.requested_date)
            self.config.customers[account_id] = customer
        if customer.connection_state == "Connected":
            return self._refuse("ALREADY_CONNECTED",
                                f"Account {account_id} is already connected to this account.")

        self._stamp()
        request.status = "Accepted" if action == "Accept" else "Rejected"
        request.response_note = note or ""
        customer.connection_state = "Connected" if action == "Accept" else "Rejected"
        customer.connection_response_date = self._today_str()
        customer.response_note = note or ""
        raised = "ConnectionAccepted" if action == "Accept" else "ConnectionRejected"
        notification = self._add_notification(raised, customer.account_id, customer.username)
        self._refresh_customer_shares(account_id)
        return {
            "status": "Ok",
            "raw_response": '<response status="Ok"/>',
            "account_id": customer.account_id,
            "connection_state": customer.connection_state,
            "notification_id": notification.notification_id,
        }

    @tool
    def list_pending_share_requests(self, kind: Optional[str] = None,
                                    account_id: Optional[str] = None,
                                    page: Optional[int] = None) -> dict:
        """List the pending property and meter share requests from connected customers.

        Args:
            kind: PropertyShare or MeterShare; null returns both.
            account_id: Restrict to one requesting customer.
            page: Page number; null returns the first page of 20.

        Returns:
            The pending share list with property and meter blocks plus a next-page link.
        """
        properties = []
        meters = []
        for req in sorted(self.config.exchange_requests.values(), key=lambda r: r.request_id):
            if req.status != "Pending":
                continue
            if req.kind not in ("PropertyShare", "MeterShare"):
                continue
            if kind is not None and req.kind != kind:
                continue
            if account_id is not None and req.account_id != account_id:
                continue
            if req.kind == "PropertyShare":
                block = {
                    "request_id": req.request_id,
                    "property_id": req.property_id,
                    "custom_field_list": [f.model_dump() for f in req.custom_field_list],
                    "access_level": req.access_level,
                    "account_id": req.account_id,
                    "username": req.username,
                    "property_info": (req.property_info.model_dump() if req.property_info else {}),
                    "audit": req.audit.model_dump(),
                    "share_audit": req.share_audit.model_dump(),
                    "requested_date": req.requested_date,
                    "response_due_date": req.response_due_date,
                    "status": req.status,
                }
                properties.append(block)
            else:
                meter = self.config.meters.get(req.meter_id)
                meters.append({
                    "request_id": req.request_id,
                    "meter_id": req.meter_id,
                    "property_id": meter.property_id if meter else "",
                    "meter_type": meter.meter_type if meter else "",
                    "unit_of_measure": meter.unit_of_measure if meter else "",
                    "access_level": req.access_level,
                    "account_id": req.account_id,
                    "username": req.username,
                    "audit": req.audit.model_dump(),
                    "share_audit": req.share_audit.model_dump(),
                    "requested_date": req.requested_date,
                    "response_due_date": req.response_due_date,
                    "status": req.status,
                })
        prop_block = self._monthly_blocks(properties, page, "/share/property/pending/list")
        meter_block = self._monthly_blocks(meters, page, "/share/meter/pending/list")
        return {"pending_list": {
            "property": prop_block["rows"],
            "meter": meter_block["rows"],
            "links": prop_block["links"] + meter_block["links"],
            "total": prop_block["total"] + meter_block["total"],
        }}

    @tool
    def respond_to_share_request(self, property_id: Optional[str] = None,
                                 meter_id: Optional[str] = None, action: Optional[str] = None,
                                 note: Optional[str] = None) -> dict:
        """Accept or reject a pending property or meter share request.

        Args:
            property_id: Property share target; from list_pending_share_requests.
            meter_id: Meter share target; from list_pending_share_requests.
            action: Accept or Reject.
            note: Optional note stored with the decision.

        Returns:
            The response envelope, the target and the granted access level.
        """
        if action not in ("Accept", "Reject"):
            return self._refuse("INVALID_ACTION", "action must be 'Accept' or 'Reject'.")
        if (property_id is None) == (meter_id is None):
            return self._refuse("SHARE_TARGET_REQUIRED",
                                "Exactly one of property_id or meter_id must be supplied.")
        target_kind = "property" if property_id else "meter"
        request = None
        for req in sorted(self.config.exchange_requests.values(), key=lambda r: r.request_id):
            if req.status != "Pending":
                continue
            if property_id and req.kind == "PropertyShare" and req.property_id == property_id:
                request = req
                break
            if meter_id and req.kind == "MeterShare" and req.meter_id == meter_id:
                request = req
                break
        if request is None:
            return self._refuse(
                "SHARE_REQUEST_NOT_FOUND",
                f"No pending {target_kind} share request exists for {property_id or meter_id}.")
        target = (self._property(property_id) if property_id else self._meter(meter_id))
        if target is None:
            return self._refuse("SHARE_REQUEST_NOT_FOUND",
                                f"No pending {target_kind} share request exists for "
                                f"{property_id or meter_id}.")
        customer = self.config.customers.get(request.account_id)
        if customer is None or customer.connection_state != "Connected":
            state = customer.connection_state if customer else "None"
            return self._refuse(
                "CUSTOMER_NOT_CONNECTED",
                f"Property share requests belong to customers that you are already connected to; "
                f"account {request.account_id} has connection_state {state}.")

        self._stamp()
        request.status = "Accepted" if action == "Accept" else "Rejected"
        request.response_note = note or ""
        granted = None
        if action == "Accept":
            granted = request.access_level
            if property_id:
                target.access_level = granted
                target.shares = [s for s in target.shares if s.account_id != self.account_id]
                target.shares.append(ShareEntry(account_id=self.account_id, access_level=granted,
                                                share_audit=self._new_audit()))
                for meter in sorted(self.config.meters.values(), key=lambda m: m.meter_id):
                    if meter.property_id == property_id:
                        meter.access_level = granted
            else:
                target.access_level = granted
        self._refresh_customer_shares(request.account_id)
        return {
            "status": "Ok",
            "raw_response": '<response status="Ok"/>',
            "target": target_kind,
            "property_id": property_id or "",
            "meter_id": meter_id or "",
            "access_level": granted,
            "request_id": request.request_id,
        }

    @tool
    def revoke_share(self, property_id: Optional[str] = None, meter_id: Optional[str] = None,
                     reason: Optional[str] = None) -> dict:
        """Remove the desk's access to a property or meter, cascading a property to its meters.

        Args:
            property_id: Property share to revoke.
            meter_id: Meter share to revoke.
            reason: Optional reason recorded on the notification.

        Returns:
            The response envelope and the counts of unshared properties and meters.
        """
        if (property_id is None) == (meter_id is None):
            return self._refuse("SHARE_TARGET_REQUIRED",
                                "Exactly one of property_id or meter_id must be supplied.")
        self._stamp()
        notifications = []
        if property_id is not None:
            prop = self._property(property_id)
            if prop is None:
                return self._refuse("SHARE_NOT_FOUND",
                                    f"No share exists for property {property_id}.")
            if prop.access_level == "None" and not any(
                    m.access_level != "None" for m in self.config.meters.values()
                    if m.property_id == property_id):
                return self._refuse("SHARE_NOT_FOUND",
                                    f"No share exists for property {property_id}.")
            prop.access_level = "None"
            prop.shares = [s for s in prop.shares if s.account_id != self.account_id]
            unshared_properties = 1
            unshared_meters = 0
            for meter in sorted(self.config.meters.values(), key=lambda m: m.meter_id):
                if meter.property_id != property_id:
                    continue
                if meter.access_level == "None":
                    continue
                meter.access_level = "None"
                unshared_meters += 1
                notifications.append(self._add_notification(
                    "MeterUnshared", meter.shared_by_account_id, self.username,
                    property_id=property_id, meter_id=meter.meter_id))
            notifications.append(self._add_notification(
                "PropertyUnshared", prop.account_id, prop.username, property_id=property_id))
            self._refresh_customer_shares(prop.account_id)
        else:
            meter = self._meter(meter_id)
            if meter is None or meter.access_level == "None":
                return self._refuse("SHARE_NOT_FOUND", f"No share exists for meter {meter_id}.")
            meter.access_level = "None"
            unshared_properties = 0
            unshared_meters = 1
            notifications.append(self._add_notification(
                "MeterUnshared", meter.shared_by_account_id, self.username, meter_id=meter.meter_id))
            self._refresh_customer_shares(meter.shared_by_account_id)
        raised = []
        for row in notifications:
            if row.notification_type not in raised:
                raised.append(row.notification_type)
        return {
            "status": "Ok",
            "raw_response": '<response status="Ok"/>',
            "unshared_properties": unshared_properties,
            "unshared_meters": unshared_meters,
            "notifications_raised": raised,
            "reason": reason or "",
        }

    @tool
    def list_exchange_notifications(self, clear: bool = False,
                                    since: Optional[str] = None) -> dict:
        """Read the disconnect and unshare event ledger.

        Args:
            clear: When true, marks every returned notification read.
            since: Only events created on or after this date.

        Returns:
            The notification rows and the total count.
        """
        rows = []
        for note in sorted(self.config.notifications.values(),
                           key=lambda n: (n.created_date, n.notification_id)):
            if since is not None and note.created_date[:10] < since:
                continue
            if clear:
                note.read = True
            rows.append(note.model_dump())
        return {"notifications": rows, "total": len(rows)}

    # -- 8. customer data requests and responses ---------------------------

    @tool
    def list_data_requests(self, customer_id: Optional[str] = None, status: Optional[str] = None,
                           due_before: Optional[str] = None) -> dict:
        """List the inbound data requests raised by one customer.

        Args:
            customer_id: Customer whose data requests are listed.
            status: Request status filter.
            due_before: Only requests due on or before this date.

        Returns:
            The customer's data requests and the total count.
        """
        if customer_id is None or customer_id not in self.config.customers:
            return self._refuse("CUSTOMER_NOT_FOUND",
                                f"No customer with account id {customer_id} is connected to this account.")
        rows = []
        for req in sorted(self.config.data_requests.values(), key=lambda r: r.data_request_id):
            if req.customer_id != customer_id:
                continue
            if status is not None and req.status != status:
                continue
            if due_before is not None and req.due_date > due_before:
                continue
            rows.append({
                "data_request_id": req.data_request_id,
                "customer_name": req.customer_name,
                "template_id": req.template_id,
                "report_name": req.report_name,
                "property_ids": list(req.property_ids),
                "requested_date": req.requested_date,
                "due_date": req.due_date,
                "status": req.status,
                "response_id": req.response_id,
            })
        return {"customer_id": customer_id, "data_requests": rows, "total": len(rows)}

    @tool
    def create_data_response(self, customer_id: Optional[str] = None,
                             data_request_id: Optional[str] = None,
                             property_ids: Optional[List[str]] = None) -> dict:
        """Open the desk's outbound response to a data request.

        Args:
            customer_id: Customer the response is addressed to.
            data_request_id: Request being answered; from list_data_requests.
            property_ids: Properties to include; must be non-empty and drawn from the request.

        Returns:
            The new data response id, its status and the property count.
        """
        request = self.config.data_requests.get(data_request_id) if data_request_id else None
        if request is None or request.customer_id != customer_id:
            return self._refuse("DATA_REQUEST_NOT_FOUND",
                                f"No data request with id {data_request_id} exists for customer "
                                f"{customer_id}.")
        if not property_ids:
            return self._refuse("NO_PROPERTIES_SELECTED",
                                "At least one property must be selected for the data response.")
        invalid = [p for p in property_ids if p not in request.property_ids]
        if invalid:
            return self._refuse("INVALID_PROPERTY_SELECTION",
                                f"Properties {', '.join(sorted(invalid))} are not covered by data "
                                f"request {request.data_request_id}.")
        if request.response_id is not None:
            return self._refuse("RESPONSE_ALREADY_EXISTS",
                                f"Data request {request.data_request_id} already has response "
                                f"{request.response_id}.")

        self._stamp()
        seq = self.config.counters.data_response
        self.config.counters.data_response = seq + 1
        response_id = f"DRESP-{seq}"
        self.config.data_responses[response_id] = DataResponse(
            data_response_id=response_id, customer_id=customer_id,
            data_request_id=request.data_request_id, property_ids=list(property_ids),
            status="Created", error_count=0,
        )
        request.response_id = response_id
        request.status = "ResponseCreated"
        self._refresh_customer_shares(customer_id)
        return {"data_response_id": response_id, "status": "Created",
                "property_count": len(property_ids)}

    @tool
    def generate_data_response(self, customer_id: Optional[str] = None,
                               data_response_id: Optional[str] = None) -> dict:
        """Run the asynchronous preview so validation errors surface before the response is sent.

        Args:
            customer_id: Customer owning the response.
            data_response_id: Response to preview; from create_data_response.

        Returns:
            The response status, the preview error count and the preview date.
        """
        response = self.config.data_responses.get(data_response_id) if data_response_id else None
        if response is None or response.customer_id != customer_id:
            return self._refuse("DATA_RESPONSE_NOT_FOUND",
                                f"No data response with id {data_response_id} exists for customer "
                                f"{customer_id}.")
        if response.status == "PreviewGenerating":
            return self._refuse("PREVIEW_ALREADY_RUNNING",
                                f"A preview for data response {response.data_response_id} is "
                                f"already generating.")
        if response.status == "Sent":
            return {"data_response_id": response.data_response_id, "status": "Sent",
                    "error_count": response.error_count,
                    "preview_generated_date": response.preview_generated_date}
        self._stamp()
        errors = self._response_validation_errors(response)
        response.status = "PreviewReady" if not errors else "PreviewFailed"
        response.error_count = len(errors)
        response.preview_generated_date = self._today_str()
        request = self.config.data_requests.get(response.data_request_id)
        if request is not None and not errors:
            request.status = "ResponsePreviewed"
        return {"data_response_id": response.data_response_id, "status": response.status,
                "error_count": response.error_count,
                "preview_generated_date": response.preview_generated_date}

    @tool
    def get_data_response_errors(self, customer_id: Optional[str] = None,
                                 data_response_id: Optional[str] = None) -> dict:
        """Show which property and field failed preview validation.

        Args:
            customer_id: Customer owning the response.
            data_response_id: Response whose preview errors are downloaded.

        Returns:
            The per-property preview error rows.
        """
        response = self.config.data_responses.get(data_response_id) if data_response_id else None
        if response is None or response.customer_id != customer_id:
            return self._refuse("DATA_RESPONSE_NOT_FOUND",
                                f"No data response with id {data_response_id} exists for customer "
                                f"{customer_id}.")
        if response.status == "Created":
            return self._refuse("PREVIEW_NOT_GENERATED",
                                f"No preview exists yet for data response {response.data_response_id}.")
        return {"data_response_id": response.data_response_id,
                "errors": self._response_validation_errors(response)}

    @tool
    def send_data_response(self, customer_id: Optional[str] = None,
                           data_response_id: Optional[str] = None,
                           confirm: Optional[bool] = None) -> dict:
        """Transmit a previewed data response to the customer.

        Args:
            customer_id: Customer owning the response.
            data_response_id: Response to transmit.
            confirm: Must be true to transmit.

        Returns:
            The response status, the send date and the receipt flag.
        """
        response = self.config.data_responses.get(data_response_id) if data_response_id else None
        if response is None or response.customer_id != customer_id:
            return self._refuse("DATA_RESPONSE_NOT_FOUND",
                                f"No data response with id {data_response_id} exists for customer "
                                f"{customer_id}.")
        if confirm is not True:
            return self._refuse("CONFIRMATION_REQUIRED",
                                "confirm must be true to send a data response.")
        if response.status == "Sent":
            return {"data_response_id": response.data_response_id, "status": "Sent",
                    "sent_date": response.sent_date,
                    "receipt_available": response.receipt_available}
        if response.status == "PreviewFailed" or (
                response.status == "PreviewReady" and response.error_count > 0):
            return self._refuse("PREVIEW_HAS_ERRORS",
                                f"The data response preview reported {response.error_count} "
                                f"validation error and cannot be sent.")
        if response.status != "PreviewReady":
            return self._refuse("PREVIEW_NOT_READY",
                                f"Data response {response.data_response_id} has no ready preview.")
        self._stamp()
        response.status = "Sent"
        response.sent_date = self._today_str()
        response.receipt_available = True
        request = self.config.data_requests.get(response.data_request_id)
        if request is not None:
            request.status = "ResponseSent"
        self._refresh_customer_shares(customer_id)
        return {"data_response_id": response.data_response_id, "status": "Sent",
                "sent_date": response.sent_date, "receipt_available": response.receipt_available}

    # -- 9. verification ---------------------------------------------------

    def _verification_payload(self, record: Optional[VerificationRecord], property_id: str) -> dict:
        if record is None:
            return {"property_id": property_id, "verified": False, "verification_date": "",
                    "verifier_name": "", "company_name": "", "professional_designations": [],
                    "associated_energy_audit": False, "audit_conducted_date": None}
        return record.model_dump()

    @tool
    def get_property_verification(self, property_id: Optional[str] = None) -> dict:
        """Read the professional verification block recorded under a property.

        Args:
            property_id: Property whose verification is read.

        Returns:
            The verification block with designations and licences.
        """
        prop = self._property(property_id)
        if prop is None:
            return self._refuse("PROPERTY_NOT_FOUND",
                                f"No property with id {property_id} is shared with this account.")
        if prop.access_level == "None":
            return self._refuse("PROPERTY_NOT_SHARED",
                                f"Property {prop.property_id} is not shared with account {self.account_id}.")
        return self._verification_payload(self.config.verifications.get(prop.property_id),
                                          prop.property_id)

    @tool
    def record_property_verification(self, property_id: Optional[str] = None,
                                     verified: Optional[bool] = None,
                                     verification_date: Optional[str] = None,
                                     verifier_name: Optional[str] = None,
                                     company_name: Optional[str] = None,
                                     professional_designations: Optional[List[Dict[str, Union[str, List[str]]]]] = None) -> dict:
        """Record the licensed professional's verification under a property.

        Args:
            property_id: Property receiving the verification.
            verified: Whether the professional verification was performed.
            verification_date: Date of verification; must not be after the metric year.
            verifier_name: Name of the licensed professional.
            company_name: Firm the verifier belongs to.
            professional_designations: [{designation_type_id, licenses}] validated against reference data.

        Returns:
            The stored verification block with status Recorded.
        """
        prop = self._property(property_id)
        if prop is None:
            return self._refuse("PROPERTY_NOT_FOUND",
                                f"No property with id {property_id} is shared with this account.")
        if prop.access_level == "None":
            return self._refuse("PROPERTY_NOT_SHARED",
                                f"Property {prop.property_id} is not shared with account {self.account_id}.")
        if prop.access_level != "Read Write":
            return self._refuse("READ_ONLY_ACCESS",
                                f"Write access to property {prop.property_id} is required to record "
                                f"a verification.")
        if verified is None:
            return self._refuse("INVALID_VERIFICATION", "verified is required.")
        date_value = parse_date(verification_date)
        if date_value is None:
            return self._refuse("INVALID_VERIFICATION",
                                "verification_date must be an ISO-8601 date.")

        raw = professional_designations or []
        if not isinstance(raw, list):
            return self._refuse("UNKNOWN_DESIGNATION_TYPE",
                                "professional_designations must be a list of designation objects.")
        designations: List[ProfessionalDesignation] = []
        for item in raw:
            if not isinstance(item, dict):
                return self._refuse("UNKNOWN_DESIGNATION_TYPE",
                                    "each professional designation must be an object.")
            type_id = str(item.get("designation_type_id") or "").strip()
            type_name = str(item.get("designation_type") or "").strip()
            if type_id and type_id in DESIGNATION_BY_ID:
                type_name = DESIGNATION_BY_ID[type_id]
            elif type_name and type_name in DESIGNATION_BY_CODE:
                type_id = DESIGNATION_BY_CODE[type_name]
            else:
                return self._refuse(
                    "UNKNOWN_DESIGNATION_TYPE",
                    f"'{type_id or type_name}' is not a professional_designations reference value.")
            licenses = item.get("licenses") or []
            if not isinstance(licenses, list):
                return self._refuse("UNKNOWN_DESIGNATION_TYPE",
                                    "licenses must be a list of licence identifiers.")
            designations.append(ProfessionalDesignation(
                designation_type_id=type_id, designation_type=type_name,
                licenses=[str(l) for l in licenses]))

        compliance_year = self._compliance_year()
        metric_year_end = date(compliance_year, 12, 31)
        if date_value > metric_year_end:
            return self._refuse(
                "VERIFICATION_DATE_AFTER_METRIC_YEAR",
                f"Verification date {date_value.isoformat()} is after the end of metric year "
                f"{compliance_year}.")

        self._stamp()
        record = VerificationRecord(
            property_id=prop.property_id, verified=bool(verified),
            verification_date=date_value.isoformat(), verifier_name=verifier_name or "",
            company_name=company_name or "", professional_designations=designations,
            associated_energy_audit=False, audit_conducted_date=None,
        )
        self.config.verifications[prop.property_id] = record
        prop.verification_recorded = bool(verified)
        out = record.model_dump()
        out["status"] = "Recorded"
        return out

    # -- 10. certification -------------------------------------------------

    def _active_certification(self, property_id: str) -> Optional[Certification]:
        today = self._today()
        for cert in sorted(self.config.certifications.values(), key=lambda c: c.certification_id):
            if cert.property_id != property_id:
                continue
            if cert.status in ("Awarded", "Applied") and parse_date(cert.certified_to) is not None:
                if parse_date(cert.certified_to) >= today:
                    return cert
        return None

    @tool
    def apply_for_energy_star_certification(self, property_id: Optional[str] = None,
                                            period_ending_date: Optional[str] = None,
                                            applied_date: Optional[str] = None,
                                            score_override: Optional[int] = None) -> dict:
        """Turn a verified score of at least 75 into a dated ENERGY STAR certification.

        Args:
            property_id: Property being certified.
            period_ending_date: The metric year the score belongs to, e.g. 2025-12-31.
            applied_date: Date of application; the base of certified_to.
            score_override: Optional score assertion; must match the computed score.

        Returns:
            The awarded certification, or a denied outcome carrying the denial reasons.
        """
        windows = self._windows()
        prop = self._property(property_id)
        if prop is None:
            return self._refuse("PROPERTY_NOT_FOUND",
                                f"No property with id {property_id} is shared with this account.")
        if prop.access_level == "None":
            return self._refuse("PROPERTY_NOT_SHARED",
                                f"Property {prop.property_id} is not shared with account {self.account_id}.")
        period = parse_date(period_ending_date)
        applied = parse_date(applied_date)
        if period is None:
            return self._refuse("INVALID_PERIOD",
                                "period_ending_date must be an ISO-8601 date such as 2025-12-31.")
        if applied is None:
            return self._refuse("INVALID_PERIOD", "applied_date must be an ISO-8601 date.")
        key = f"{prop.property_id}:{period.year}-{period.month:02d}"
        result = self.config.metric_results.get(key)
        if result is None:
            return self._refuse("SCORE_NOT_AVAILABLE",
                                f"No metrics have been computed for property {prop.property_id} for "
                                f"the period ending {period.isoformat()}.")
        score_value = next((m.value for m in result.metrics if m.name == "score"), None)
        score = int(score_value) if score_value is not None else None
        try:
            override_value = None if score_override is None else int(score_override)
        except (TypeError, ValueError):
            return self._refuse("INVALID_SCORE_OVERRIDE", "score_override must be an integer.")
        if score_override is not None and score != override_value:
            return self._refuse("SCORE_OVERRIDE_MISMATCH",
                                f"score_override {score_override} does not match the computed score "
                                f"{score}.")

        verification = self.config.verifications.get(prop.property_id)
        if verification is None or not verification.verified or not verification.professional_designations:
            return self._refuse(
                "VERIFICATION_MISSING",
                f"Property {prop.property_id} has no recorded professional verification; a verified "
                f"licensed professional sign-off is required before applying.")

        active = self._active_certification(prop.property_id)
        if active is not None:
            return self._refuse(
                "CERTIFICATION_ALREADY_ACTIVE",
                f"Certification {active.certification_id} for property {prop.property_id} is valid "
                f"until {active.certified_to}.")

        if score is None:
            return self._refuse("SCORE_NOT_AVAILABLE",
                                f"No ENERGY STAR score is available for property {prop.property_id} "
                                f"for the period ending {period.isoformat()}.")
        if score < windows.min_score_for_certification:
            return {
                "error": "SCORE_BELOW_THRESHOLD",
                "message": f"Score {score} is below the ENERGY STAR certification threshold of "
                           f"{windows.min_score_for_certification}.",
                "certification_id": None,
                "property_id": prop.property_id,
                "period_ending_date": period.isoformat(),
                "score": score,
                "status": "Denied",
                "denial_reasons": ["SCORE_BELOW_THRESHOLD"],
            }

        self._stamp()
        designation = verification.professional_designations[0]
        verified_by = f"{verification.verifier_name}, {designation.designation_type}".strip(", ")
        seq = self.config.counters.certification
        self.config.counters.certification = seq + 1
        certification_id = f"CERT-{applied.year}-{seq:03d}"
        certified_to = add_months(applied, windows.certification_valid_months)
        cert = Certification(
            certification_id=certification_id, property_id=prop.property_id,
            period_ending_date=period.isoformat(), score=score, status="Awarded",
            applied_date=applied.isoformat(), awarded_date=applied.isoformat(),
            certified_to=certified_to.isoformat(), renewal_due_date=certified_to.isoformat(),
            verified_by=verified_by, denial_reasons=[],
        )
        self.config.certifications[certification_id] = cert
        return {
            "certification_id": cert.certification_id,
            "property_id": cert.property_id,
            "period_ending_date": cert.period_ending_date,
            "score": cert.score,
            "status": cert.status,
            "applied_date": cert.applied_date,
            "awarded_date": cert.awarded_date,
            "certified_to": cert.certified_to,
            "renewal_due_date": cert.renewal_due_date,
            "verified_by": cert.verified_by,
        }

    # -- 11. benchmarking submissions --------------------------------------

    def _metric_year_gaps(self, prop: Property, compliance_year: int) -> List[dict]:
        ws, we = metric_window(compliance_year, 12)
        missing: List[dict] = []
        for meter in self._in_use_meters(prop.property_id):
            cov = self._coverage_for(meter, ws, we)
            records = self._records_in(meter.meter_id, ws, we)
            if meter.metered:
                for gap in cov.gaps:
                    missing.append({"meter_id": meter.meter_id, "meter_type": meter.meter_type,
                                    "start_date": gap.start_date, "end_date": gap.end_date,
                                    "months_covered": cov.months_covered})
            elif not records:
                missing.append({"meter_id": meter.meter_id, "meter_type": meter.meter_type,
                                "start_date": ws.isoformat(), "end_date": we.isoformat(),
                                "months_covered": 0})
        return missing

    @tool
    def file_benchmarking_submission(self, property_id: Optional[str] = None,
                                     compliance_year: Optional[int] = None,
                                     filed_date: Optional[str] = None,
                                     water_included: bool = False,
                                     attest: Optional[bool] = None,
                                     amendment_reason: Optional[str] = None) -> dict:
        """File the annual benchmarking submission for one property and compliance year.

        Args:
            property_id: Property being filed.
            compliance_year: Calendar year benchmarked; the period ends YYYY-12-31.
            filed_date: Date of filing; used to compute lateness and penalties.
            water_included: Must be true where the property has water meters.
            attest: Must be true to file.
            amendment_reason: Set when filing an Amendment correcting an earlier submission.

        Returns:
            The submission record, or a refusal carrying the missing metric-year ranges.
        """
        windows = self._windows()
        prop = self._property(property_id)
        if prop is None:
            return self._refuse("PROPERTY_NOT_FOUND",
                                f"No property with id {property_id} is shared with this account.")
        if prop.access_level == "None":
            return self._refuse("PROPERTY_NOT_SHARED",
                                f"Property {prop.property_id} is not shared with account {self.account_id}.")
        if prop.access_level != "Read Write":
            return self._refuse("READ_ONLY_ACCESS",
                                f"Write access to property {prop.property_id} is required to file a "
                                f"benchmarking submission.")
        if attest is not True:
            return self._refuse("ATTESTATION_REQUIRED",
                                "attest must be true to file a benchmarking submission.")
        try:
            year = int(compliance_year)
        except (TypeError, ValueError):
            return self._refuse("INVALID_COMPLIANCE_YEAR",
                                "compliance_year is required and must be an integer.")
        filing = parse_date(filed_date)
        if filing is None:
            return self._refuse("INVALID_FILED_DATE", "filed_date must be an ISO-8601 date.")
        if not self._is_covered(prop):
            return self._refuse(
                "NOT_COVERED_BY_ORDINANCE",
                f"Property {prop.property_id} records {self._property_sqft(prop):,.0f} gross square "
                f"feet and is not covered by {NYC_REGULATION}, which applies above "
                f"{LL84_THRESHOLD_SQ_FT:,.0f} square feet.")

        existing = self._submission_for(prop.property_id, year)
        if existing is not None and not amendment_reason:
            return self._refuse(
                "SUBMISSION_ALREADY_FILED",
                f"Compliance year {year} has already been filed for property {prop.property_id} as "
                f"{existing.submission_id}; file an amendment with amendment_reason to correct it.")

        missing = self._metric_year_gaps(prop, year)
        if missing:
            covered = min((m["months_covered"] for m in missing), default=0)
            detail = missing[0]
            return self._refuse(
                "METRIC_YEAR_INCOMPLETE",
                f"Compliance year {year} cannot be filed: {covered} of "
                f"{windows.metric_year_months} full calendar months are present for "
                f"{detail['meter_type']} (meter {detail['meter_id']}).",
                missing_ranges=[{"meter_id": m["meter_id"], "start_date": m["start_date"],
                                 "end_date": m["end_date"]} for m in missing],
                statute=NYC_REGULATION,
            )

        key = f"{prop.property_id}:{year}-12"
        result = self.config.metric_results.get(key)
        if result is None:
            return self._refuse(
                "METRICS_NOT_COMPUTED",
                f"No metrics have been computed for property {prop.property_id} for the period "
                f"ending {year}-12-31; request the property metrics first.")

        water_meters = [m for m in self._in_use_meters(prop.property_id) if m.meter_type == "Water"]
        if water_meters and not water_included:
            return self._refuse(
                "WATER_DATA_MISSING",
                f"Property {prop.property_id} has water meter(s) "
                f"{', '.join(m.meter_id for m in water_meters)}; water_included must be true so "
                f"water consumption is reported.")

        self._stamp()
        deadlines = self._submission_deadlines(year)
        base_due = deadlines[0]
        if filing <= base_due:
            effective_due = base_due
            days_late = 0
            on_time = True
            missed = 0
            filing_type = "Annual"
            status = "Filed"
        else:
            missed = sum(1 for d in deadlines if d < filing)
            future = [d for d in deadlines if d >= filing]
            effective_due = future[0] if future else deadlines[-1]
            days_late = (filing - base_due).days
            on_time = False
            filing_type = "QuarterlyFallback"
            status = "FiledLateAsQuarterly" if future else "Violation"
        penalty = min(missed * windows.ll84_penalty_cents, windows.ll84_annual_penalty_cap_cents)
        if amendment_reason:
            filing_type = "Amendment"

        ws, we = metric_window(year, 12)
        estimated = any(
            r.estimated_value
            for m in self._in_use_meters(prop.property_id)
            for r in self._records_in(m.meter_id, ws, we)
        )
        values = {m.name: m.value for m in result.metrics}
        score_value = values.get("score")
        water_total = sum(
            r.usage for m in water_meters for r in self._records_in(m.meter_id, ws, we)
        )
        water_value = values.get("totalWaterUse")
        if water_value is None:
            water_value = water_total if water_meters else None

        seq = self.config.counters.submission
        self.config.counters.submission = seq + 1
        submission_id = f"LL84-{year}-{seq:04d}"
        prior_count = sum(1 for s in self.config.submissions.values()
                          if s.property_id == prop.property_id)
        submission = BenchmarkingSubmission(
            submission_id=submission_id, property_id=prop.property_id, property_name=prop.name,
            jurisdiction=NYC_JURISDICTION, statute=NYC_STATUTE, compliance_year=year,
            filing_type=filing_type, period_ending_date=f"{year}-12-31",
            due_date=effective_due.isoformat(), filed_date=filing.isoformat(),
            days_late=days_late, on_time=on_time, status=status,
            water_included=bool(water_included),
            reported_metrics=ReportedMetrics(
                energy_star_score=int(score_value) if score_value is not None else None,
                site_eui=values.get("siteEUI"),
                source_eui=values.get("sourceEUI"),
                total_ghg_emissions=values.get("totalGHGEmissions"),
                total_water_use=water_value,
            ),
            data_quality_flag="EstimatedDataPresent" if estimated else "Complete",
            confirmation_number=f"NYC-{filing.year}-{prop.property_id[-4:]}-{prior_count + 1:02d}",
            penalty_cents_accrued=penalty,
            revision_of=existing.submission_id if (existing is not None and amendment_reason) else None,
        )
        self.config.submissions[submission_id] = submission
        if existing is not None:
            existing.status = "Amended"
        prop.ordinance = Ordinance(
            jurisdiction=NYC_JURISDICTION, covered=True, compliance_year=year,
            filing_status=("Filed" if on_time else "Late"),
            last_filed_date=filing.isoformat(),
            penalty_cents_accrued=penalty,
            audit_due_date=prop.ordinance.audit_due_date,
            retro_commissioning_due_date=prop.ordinance.retro_commissioning_due_date,
        )
        return submission.model_dump()

    @tool
    def list_benchmarking_submissions(self, property_id: Optional[str] = None,
                                      compliance_year: int = 2025, status: Optional[str] = None,
                                      violation_only: bool = False) -> dict:
        """List the benchmarking filing ledger for the portfolio.

        Args:
            property_id: Restrict to one property.
            compliance_year: Compliance year to report.
            status: Filing status filter.
            violation_only: Return only submissions in violation.

        Returns:
            Submission rows with lateness, penalty and deadline information.
        """
        rows = []
        for sub in sorted(self.config.submissions.values(), key=lambda s: s.submission_id):
            if property_id is not None and sub.property_id != property_id:
                continue
            if compliance_year is not None and sub.compliance_year != compliance_year:
                continue
            if status is not None and sub.status != status:
                continue
            if violation_only and sub.status != "Violation":
                continue
            rows.append({
                "submission_id": sub.submission_id,
                "property_id": sub.property_id,
                "property_name": sub.property_name,
                "compliance_year": sub.compliance_year,
                "filing_type": sub.filing_type,
                "status": sub.status,
                "due_date": sub.due_date,
                "filed_date": sub.filed_date,
                "days_late": sub.days_late,
                "on_time": sub.on_time,
                "penalty_cents_accrued": sub.penalty_cents_accrued,
                "next_deadline": f"{sub.compliance_year + 2}-05-01",
                "overdue_count": (sub.penalty_cents_accrued // self._windows().ll84_penalty_cents
                                  if self._windows().ll84_penalty_cents else 0),
                "revision_of": sub.revision_of,
            })
        return {"submissions": rows, "total": len(rows)}

    # -- 12. deadlines and compliance --------------------------------------

    @tool
    def list_deadlines(self, category: Optional[str] = None, property_id: Optional[str] = None,
                       horizon_days: int = 30, include_overdue: bool = True) -> dict:
        """List every dated obligation in the desk, measured against the simulated today.

        Args:
            category: deadline_categories code filter.
            property_id: Restrict to one property and the records that belong to it.
            horizon_days: Only deadlines due within this many days of today.
            include_overdue: Include deadlines already past due.

        Returns:
            Deadline rows with days_remaining and status, plus the overdue and due-soon counts.
        """
        today = self._today()
        windows = self._windows()
        horizon = horizon_days if isinstance(horizon_days, int) else 30
        rows: List[dict] = []

        def add(cat, entity_ref, obligation, regulation, basis, due, owner=None):
            days = (due - today).days
            if days < 0:
                state = "OVERDUE"
            elif days <= 30:
                state = "DUE_SOON"
            else:
                state = "SCHEDULED"
            rows.append({
                "category": cat, "entity_ref": entity_ref, "obligation": obligation,
                "regulation": regulation, "basis_date": basis.isoformat(),
                "due_date": due.isoformat(), "days_remaining": days, "status": state,
                "_owner": owner or entity_ref,
            })

        compliance_year = self._compliance_year()
        for prop in sorted(self.config.properties.values(), key=lambda p: p.property_id):
            if prop.access_level == "None":
                continue
            if self._is_covered(prop) and self._submission_for(prop.property_id, compliance_year) is None:
                deadlines = self._submission_deadlines(compliance_year)
                for index, deadline in enumerate(deadlines):
                    if deadline < today:
                        add("LL84_FILING" if index == 0 else "LL84_QUARTERLY_FALLBACK",
                            prop.property_id,
                            f"File the {compliance_year} annual benchmarking submission for a "
                            f"covered building",
                            NYC_REGULATION, date(compliance_year + 1, 1, 1), deadline,
                            owner=prop.property_id)
                    else:
                        add("LL84_FILING" if index == 0 else "LL84_QUARTERLY_FALLBACK",
                            prop.property_id,
                            f"File the {compliance_year} annual benchmarking submission for a "
                            f"covered building",
                            NYC_REGULATION, date(compliance_year + 1, 1, 1), deadline,
                            owner=prop.property_id)
                        break
            if prop.metric_summary.energy_star_score is not None and \
                    prop.metric_summary.energy_star_score >= windows.min_score_for_certification and \
                    not prop.verification_recorded:
                basis = parse_date(prop.metric_summary.period_ending_date) or date(compliance_year, 12, 31)
                add("VERIFICATION_REQUIRED", prop.property_id,
                    "Record the licensed professional verification required before applying for "
                    "ENERGY STAR certification",
                    "ENERGY STAR building certification",
                    basis, date(compliance_year + 1, 5, 1), owner=prop.property_id)
            ws, we = metric_window(compliance_year, 12)
            for meter in self._in_use_meters(prop.property_id):
                cov = self._coverage_for(meter, ws, we)
                if cov.gaps or cov.overlaps:
                    add("METER_DATA_GAP", meter.meter_id,
                        f"Load the missing or overlapping billing periods for meter "
                        f"{meter.meter_id} so the {compliance_year} metric year is complete",
                        NYC_REGULATION, ws, date(compliance_year + 1, 5, 1),
                        owner=prop.property_id)

        for cert in sorted(self.config.certifications.values(), key=lambda c: c.certification_id):
            due = parse_date(cert.certified_to)
            if due is None:
                continue
            if cert.status not in ("Awarded", "Expired"):
                continue
            add("CERTIFICATION_RENEWAL", cert.certification_id,
                "Renew ENERGY STAR certification (valid 12 months) with a new period-ending score",
                "ENERGY STAR building certification", parse_date(cert.awarded_date) or due, due,
                owner=cert.property_id)

        for req in sorted(self.config.exchange_requests.values(), key=lambda r: r.request_id):
            if req.status != "Pending":
                continue
            due = parse_date(req.response_due_date)
            basis = parse_date(req.requested_date)
            if due is None or basis is None:
                continue
            label = "connection" if req.kind == "Connection" else (
                "property share" if req.kind == "PropertyShare" else "meter share")
            add("SHARE_REQUEST_RESPONSE", req.request_id,
                f"Answer the pending {label} request from account {req.account_id}",
                "Portfolio Manager Connection/Share Services: respond to the pending request",
                basis, due, owner=req.property_id or req.meter_id)

        for req in sorted(self.config.data_requests.values(), key=lambda r: r.data_request_id):
            if req.status in ("ResponseSent", "Failed", "Expired"):
                continue
            due = parse_date(req.due_date)
            basis = parse_date(req.requested_date)
            if due is None or basis is None:
                continue
            for pid in sorted(req.property_ids):
                add("DATA_RESPONSE_DUE", req.data_request_id,
                    f"Send the data response for request {req.data_request_id} to customer "
                    f"{req.customer_id}",
                    "Portfolio Manager Data Response Services: data request response due",
                    basis, due, owner=pid)

        selected = []
        for row in rows:
            if category is not None and row["category"] != category:
                continue
            if property_id is not None and row["_owner"] != property_id:
                continue
            if row["days_remaining"] < 0:
                if not include_overdue:
                    continue
            elif row["days_remaining"] > horizon:
                continue
            selected.append(row)
        selected.sort(key=lambda r: (r["due_date"], r["category"], r["entity_ref"], r["obligation"]))

        out = []
        for index, row in enumerate(selected):
            row = dict(row)
            row.pop("_owner", None)
            row["deadline_id"] = f"DL-{index + 101:04d}"
            out.append({k: row[k] for k in ("deadline_id", "category", "entity_ref", "obligation",
                                            "regulation", "basis_date", "due_date",
                                            "days_remaining", "status")})
        overdue = sum(1 for r in out if r["status"] == "OVERDUE")
        due_soon = sum(1 for r in out if r["status"] == "DUE_SOON")
        return {"as_of": self._today_str(), "deadlines": out, "overdue_count": overdue,
                "due_soon_count": due_soon}

    @tool
    def check_compliance(self, property_id: Optional[str] = None,
                         compliance_year: int = 2025) -> dict:
        """Audit one property or the whole portfolio and report violations and warnings.

        Args:
            property_id: Audit one property; null audits the portfolio.
            compliance_year: Compliance year audited.

        Returns:
            The as_of date, the audit scope and the violation and warning rows.
        """
        today = self._today()
        windows = self._windows()
        year = compliance_year if isinstance(compliance_year, int) else self._compliance_year()
        violations: List[dict] = []
        warnings: List[dict] = []
        ws, we = metric_window(year, 12)

        def violation(code, entity_ref, message, regulation):
            violations.append({"code": code, "entity_ref": entity_ref, "message": message,
                               "regulation": regulation})

        def warning(code, entity_ref, message, regulation):
            warnings.append({"code": code, "entity_ref": entity_ref, "message": message,
                             "regulation": regulation})

        if property_id is not None and property_id not in self.config.properties:
            return self._refuse("PROPERTY_NOT_FOUND",
                                f"No property with id {property_id} is shared with this account.")

        scope_props = [p for p in sorted(self.config.properties.values(), key=lambda p: p.property_id)
                       if p.access_level != "None"
                       and (property_id is None or p.property_id == property_id)]

        for prop in scope_props:
            pid = prop.property_id
            if self._is_covered(prop) and self._submission_for(pid, year) is None:
                deadlines = self._submission_deadlines(year)
                elapsed = [d for d in deadlines if d < today]
                if elapsed:
                    violation("LL84_FILING_MISSED", pid,
                              f"No {year} benchmarking submission has been filed for {prop.name}; "
                              f"{len(elapsed)} statutory deadline(s) have elapsed "
                              f"(first missed {elapsed[0].isoformat()}).",
                              NYC_REGULATION)
            missing = self._metric_year_gaps(prop, year)
            for item in missing:
                if item["months_covered"] < windows.metric_year_months:
                    violation("METRIC_YEAR_INCOMPLETE", pid,
                              f"{item['meter_type']} covers {item['months_covered']} of "
                              f"{windows.metric_year_months} full months for the {year} metric year.",
                              NYC_REGULATION)
            for meter in self._in_use_meters(pid):
                cov = self._coverage_for(meter, ws, we)
                if cov.gaps or cov.overlaps:
                    violation("METER_GAP_OR_OVERLAP_IN_METRIC_YEAR", pid,
                              f"Meter {meter.meter_id} ({meter.meter_type}) has "
                              f"{len(cov.gaps)} gap(s) and {len(cov.overlaps)} overlap(s) inside the "
                              f"{year} metric year.",
                              NYC_REGULATION)
            blockers = self._score_blockers_for(prop, year, 12)
            if prop.metric_summary.energy_star_score is None and blockers:
                violation("SCORE_NOT_AVAILABLE_WITH_BLOCKERS", pid,
                          f"No ENERGY STAR score is available for {prop.name}: "
                          f"{', '.join(sorted({b['blocker_code'] for b in blockers}))}.",
                          "ENERGY STAR score requirements")
            submission = self._submission_for(pid, year)
            if submission is not None and submission.data_quality_flag == "EstimatedDataPresent":
                violation("SUBMISSION_FILED_WITH_ESTIMATED_DATA", pid,
                          f"Submission {submission.submission_id} reports estimated meter data for "
                          f"the {year} metric year.",
                          NYC_REGULATION)
            for cert in sorted(self.config.certifications.values(), key=lambda c: c.certification_id):
                if cert.property_id != pid:
                    continue
                expiry = parse_date(cert.certified_to)
                if cert.status in ("Awarded", "Expired") and expiry is not None and expiry < today:
                    violation("CERTIFICATION_EXPIRED", cert.certification_id,
                              f"Certification {cert.certification_id} expired on "
                              f"{cert.certified_to}; renewal needs a fresh score for a new "
                              f"period-ending date.",
                              "ENERGY STAR building certification")
                    if not prop.verification_recorded:
                        violation("VERIFICATION_MISSING_FOR_CERTIFICATION", pid,
                                  f"Property {prop.name} has no recorded professional verification "
                                  f"for its certification renewal.",
                                  "ENERGY STAR certification eligibility")
                elif cert.status == "Awarded" and expiry is not None and \
                        (expiry - today).days <= windows.share_request_response_days:
                    warning("CERTIFICATION_RENEWAL_DUE_SOON", cert.certification_id,
                            f"Certification {cert.certification_id} expires on {cert.certified_to}.",
                            "ENERGY STAR building certification")

            score = prop.metric_summary.energy_star_score
            if score is not None and score < windows.min_score_for_certification:
                warning("SCORE_BELOW_CERTIFICATION_THRESHOLD", pid,
                        f"Score {score} is below the ENERGY STAR certification threshold of "
                        f"{windows.min_score_for_certification}.",
                        "ENERGY STAR certification eligibility")
            uses = self._uses(pid)
            if uses:
                total_gfa = sum(self._sqft(u.gross_floor_area) for u in uses) or 1.0
                eligible = [u for u in uses if PROPERTY_TYPE_TABLE.get(u.use_type, {}).get("eligible")]
                if eligible:
                    best = max(self._sqft(u.gross_floor_area) for u in eligible) / total_gfa * 100.0
                    if best < windows.min_single_eligible_use_pct:
                        warning("SINGLE_USE_GFA_BELOW_50_PCT", pid,
                                f"The largest score-eligible property use covers {best:.1f}% of "
                                f"gross floor area, below the required "
                                f"{windows.min_single_eligible_use_pct}%.",
                                "ENERGY STAR score requirements")
                for use in eligible:
                    if use.use_type in EXEMPT_HOUR_TYPES:
                        continue
                    if use.weekly_operating_hours < windows.min_weekly_operating_hours:
                        warning("OPERATING_HOURS_BELOW_MINIMUM", pid,
                                f"{use.use_type} use is recorded at "
                                f"{use.weekly_operating_hours:g} weekly operating hours, below the "
                                f"required {windows.min_weekly_operating_hours}.",
                                "ENERGY STAR score requirements")

        if property_id is None:
            for req in sorted(self.config.exchange_requests.values(), key=lambda r: r.request_id):
                if req.status != "Pending":
                    continue
                due = parse_date(req.response_due_date)
                if due is None or due >= today:
                    continue
                days = (today - due).days
                violation("SHARE_REQUEST_UNANSWERED", req.request_id,
                          f"{'Property' if req.kind == 'PropertyShare' else req.kind} request from "
                          f"account {req.account_id} has been pending "
                          f"{days} days past its response date.",
                          "Portfolio Manager Connection/Share Services: respond to the pending request")
            for req in sorted(self.config.data_requests.values(), key=lambda r: r.data_request_id):
                if req.status in ("ResponseSent", "Failed", "Expired"):
                    continue
                due = parse_date(req.due_date)
                if due is None or due >= today:
                    continue
                violation("DATA_RESPONSE_PAST_DUE", req.data_request_id,
                          f"Data request {req.data_request_id} from customer {req.customer_id} was "
                          f"due on {req.due_date} and has not been sent.",
                          "Portfolio Manager Data Response Services: data request response due")

        scope = {"compliance_year": year}
        if property_id is not None:
            scope["property_id"] = property_id
        return {"as_of": self._today_str(), "scope": scope, "violations": violations,
                "warnings": warnings}


DATABASE_SCHEMA = [
    Address,
    GrossFloorArea,
    Audit,
    DateRange,
    PrimaryContact,
    RateLimit,
    PolicyWindows,
    ProviderAccount,
    CustomerShares,
    Customer,
    CustomField,
    PropertyInfo,
    ExchangeRequest,
    ShareEntry,
    MetricSummary,
    Ordinance,
    Property,
    PropertyUse,
    Coverage,
    Meter,
    DemandTracking,
    MeterConsumption,
    MetricEntry,
    MetricResult,
    ScoreBlocker,
    ProfessionalDesignation,
    VerificationRecord,
    Certification,
    DataRequest,
    DataResponse,
    ExchangeNotification,
    ReportedMetrics,
    BenchmarkingSubmission,
    Counters,
    BuildingPortfolioState,
]

TOOL_CLASS = BuildingPortfolioBenchmarkingDesk
