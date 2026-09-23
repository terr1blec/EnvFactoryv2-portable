"""TheatricalReleaseDistributionDesk.

A theatrical distribution, DCP/KDM key-delivery and box-office settlement desk for one
independent film distributor: it registers titles with EIDR content IDs, opens dated
release windows, masters encrypted Compositions (CPLs) named per the ISDCF Digital
Cinema Naming Convention, ships DCP packages, books screens under film-hire terms,
issues time-boxed Key Delivery Messages per (composition, media-block thumbprint)
pair, tracks receipts/ingests, records weekly box-office statements and settles film
rental against a computed dated obligation inventory.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Authoritative sources
# --------------------------------------------------------------------------------------
SRC_ISDCF = "https://www.isdcf.com/registry/general/"
SRC_DCNC = "https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/"
SRC_KDM = "https://cinepedia.com/security/key-delivery-message/"
SRC_KDM_CERTS = "https://files.isdcf.com/papers/ISDCF-Doc5-kdm-certs.pdf"
SRC_VISTA = "https://help.vista.co/hc/en-nz/articles/12122545861401-Film-hire-calculation-methods"
SRC_INGEST = "https://www.visualdatamedia.com/resources/faqs-digital-cinema-mastering/"
SRC_ONACCOUNT = "https://celluloidjunkie.com/2015/05/08/dissecting-dispute-disney-cinema-owners-film-rental-terms/"
SRC_SETTLEMENT = "https://kinolorber.com/exhibitor-information"
SRC_BOXOFFICE = "https://www.comscore.com/Products/Movies/Exhibitor-Management-System"
SRC_VEEZI_SITE = "https://api.useast.veezi.com/Help/Site"
SRC_VEEZI_SCREEN = "https://api.us.veezi.com/help/Screen"

# --------------------------------------------------------------------------------------
# Closed vocabularies (reference data)
# --------------------------------------------------------------------------------------
CONTENT_KIND_CODES = [
    "FTR", "TLR", "SHR", "ADV", "PSA", "TST", "PRO", "XSN", "EPS", "FEA", "OBR", "SNE",
]

CONTENT_KIND_NAMES = {
    "FTR": "feature",
    "TLR": "trailer",
    "SHR": "short",
    "ADV": "advertisement",
    "PSA": "public-service announcement",
    "TST": "test content",
    "PRO": "promo",
    "XSN": "external/special content",
    "EPS": "episodic",
    "FEA": "feature-episodic",
    "OBR": "opening branding",
    "SNE": "snack/event content",
}

PACKAGE_TYPES = ["OV", "VF"]

ASPECT_RATIOS = ["F", "S", "F-133", "F-166", "F-178", "F-190", "F-200", "S-220", "S-266", "C"]

AUDIO_CONFIGS = [
    "51", "71", "ATMOS", "71-ATMOS", "51-HI-VI", "71-HI-VI", "51-HI-VI-CCAP",
    "71-HI-VI-CCAP", "ATMOS-71-HI-VI", "ATMOS-DBOX", "71-Dbox", "ATMOS-VI-SL-DBOX",
]

TERRITORY_CODES = [
    "INT", "US-G", "US-PG", "US-PG13", "US-R", "US-NC17", "CA-PG", "CA-14A", "UK-12A",
    "UK-15", "DE-12", "FR-U", "FR-12", "NO-15", "SE-15", "AU-M", "BR-14", "MX-B", "JP-G",
    "US-R-INT-TD",
]

STUDIO_CODES = ["UP", "TCF", "DI", "WR", "SPE", "PAR", "LGF", "A24", "NEO", "MGM", "STX", "LRP", "NULL"]

FACILITY_CODES = ["DTB", "DLB", "DTU", "DLX", "TCF", "LRD", "NUL"]

RESOLUTIONS = ["2K", "4K"]

STANDARDS = ["SMPTE", "IOP"]

SERVER_MODELS = [
    "Dolby DSS200", "Dolby IMS2000", "Dolby IMS3000", "Barco ICMP", "Barco Alchemy ACP",
    "Doremi DCP-2K4", "Doremi DCP2000", "GDC SX-3000", "GDC SX-2000", "Qube XP-D",
    "Christie Solaria", "Christie IMB-S3", "NEC NC1000C", "NEC NC2000C", "Sony LMT-300",
    "RealD XL",
]

DEADLINE_CATEGORIES = [
    "booking_confirmation", "dcp_delivery", "dcp_ingest", "kdm_issue", "kdm_window_expiry",
    "certificate_expiry", "box_office_report", "on_account_payment",
    "film_rental_settlement", "holdover_decision", "window_open", "trailer_ingest",
]

KDM_TYPES = ["exhibition", "d_kdm"]

FORENSIC_MARKING_MODES = ["always", "selective", "none"]

DELIVERY_METHODS = ["drive", "satellite", "e_delivery"]

FILM_HIRE_METHODS = [
    {
        "method": "distributor_fixed_amount_contract",
        "description": "The Distributor receives a fixed amount for the whole contract, regardless of Box Office revenue.",
        "required_fields": ["distributor_minimum_amount"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "distributor_fixed_amount_per_session",
        "description": "The Distributor receives a fixed amount for each session played.",
        "required_fields": ["distributor_minimum_amount", "shows_per_day"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "distributor_fixed_amount_per_week",
        "description": "The Distributor receives a fixed amount per week, regardless of Box Office revenue.",
        "required_fields": ["distributor_minimum_amount"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "distributor_percentage",
        "description": "The Distributor receives a percentage of Box Office revenue - fixed for the contract, variable by week, or with a guaranteed minimum percentage. In longer contracts, the 10th week's percentage is used for the 11th and subsequent weeks.",
        "required_fields": ["distributor_share_pct", "weekly_share_pct"],
        "uses_house_costs": True,
        "source": SRC_VISTA,
    },
    {
        "method": "exhibitor_fixed_amount_per_session",
        "description": "The Exhibitor receives a fixed amount per session; the Distributor receives the remainder of the Box Office.",
        "required_fields": ["distributor_minimum_amount", "shows_per_day"],
        "uses_house_costs": True,
        "source": SRC_VISTA,
    },
    {
        "method": "exhibitor_fixed_amount_per_week",
        "description": "The Exhibitor receives a fixed amount per week, regardless of Box Office revenue. The Distributor receives all Box Office revenue less the amount specified here. Sometimes known as \"Theatre Rental\".",
        "required_fields": ["distributor_minimum_amount"],
        "uses_house_costs": True,
        "source": SRC_VISTA,
    },
    {
        "method": "minimum_average_net_ticket_price_per_capita",
        "description": "Film hire is the greater of the negotiated percentage and a minimum average net ticket price per admission.",
        "required_fields": ["min_ticket_price", "distributor_share_pct"],
        "uses_house_costs": True,
        "source": SRC_VISTA,
    },
    {
        "method": "minimum_average_guarantee_per_capita",
        "description": "Film hire is the greater of the negotiated percentage and a minimum average guarantee per admission.",
        "required_fields": ["min_ticket_price"],
        "uses_house_costs": True,
        "source": SRC_VISTA,
    },
    {
        "method": "minimum_guarantee_by_contract",
        "description": "A guaranteed minimum amount across the whole contract; the distributor is paid the greater of the percentage and the guarantee.",
        "required_fields": ["distributor_minimum_amount"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "minimum_guarantee_by_week",
        "description": "A guaranteed minimum amount for each week, applied after house-cost deductions.",
        "required_fields": ["distributor_minimum_amount", "weekly_share_pct"],
        "uses_house_costs": True,
        "source": SRC_VISTA,
    },
    {
        "method": "minimum_guarantee_combined_aggregate",
        "description": "The guarantee and the percentage are combined over the aggregate contract revenue.",
        "required_fields": ["distributor_minimum_amount"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "minimum_guarantee_comparative_aggregate",
        "description": "The aggregate guarantee is compared against the aggregate percentage and the higher is paid.",
        "required_fields": ["distributor_minimum_amount", "distributor_share_pct"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "minimum_guarantee_per_capita",
        "description": "A guaranteed minimum amount per admission.",
        "required_fields": ["min_ticket_price"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "minimum_guarantee_dual_level",
        "description": "Two guarantees, by contract and per capita, applied together.",
        "required_fields": ["distributor_minimum_amount", "min_ticket_price"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "terms_as_circuit",
        "description": "The site's circuit negotiates the terms; the desk applies the circuit-agreed percentage.",
        "required_fields": ["distributor_share_pct"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "tiered_based_on_contract_revenue",
        "description": "The distributor percentage steps down as contract revenue accumulates.",
        "required_fields": ["distributor_share_pct", "weekly_share_pct"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
    {
        "method": "tiered_screen_performance_by_week",
        "description": "The distributor percentage varies by the screen's weekly performance ladder.",
        "required_fields": ["weekly_share_pct"],
        "uses_house_costs": False,
        "source": SRC_VISTA,
    },
]

# Requirements are expressed as AND-of-OR groups over Booking fields.
_METHOD_REQUIREMENTS = {
    "distributor_fixed_amount_contract": [["distributor_minimum_amount"]],
    "distributor_fixed_amount_per_session": [["distributor_minimum_amount"]],
    "distributor_fixed_amount_per_week": [["distributor_minimum_amount"]],
    "distributor_percentage": [["distributor_share_pct", "weekly_share_pct"]],
    "exhibitor_fixed_amount_per_session": [["distributor_minimum_amount"]],
    "exhibitor_fixed_amount_per_week": [["distributor_minimum_amount"]],
    "minimum_average_net_ticket_price_per_capita": [["min_ticket_price"], ["distributor_share_pct", "weekly_share_pct"]],
    "minimum_average_guarantee_per_capita": [["min_ticket_price"]],
    "minimum_guarantee_by_contract": [["distributor_minimum_amount"]],
    "minimum_guarantee_by_week": [["distributor_minimum_amount"], ["distributor_share_pct", "weekly_share_pct"]],
    "minimum_guarantee_combined_aggregate": [["distributor_minimum_amount"]],
    "minimum_guarantee_comparative_aggregate": [["distributor_minimum_amount"]],
    "minimum_guarantee_per_capita": [["min_ticket_price"]],
    "minimum_guarantee_dual_level": [["distributor_minimum_amount"], ["min_ticket_price"]],
    "terms_as_circuit": [["distributor_share_pct", "weekly_share_pct"]],
    "tiered_based_on_contract_revenue": [["distributor_share_pct", "weekly_share_pct"]],
    "tiered_screen_performance_by_week": [["weekly_share_pct", "distributor_share_pct"]],
}

_REFERENCE_TABLES = {
    "film_hire_methods": FILM_HIRE_METHODS,
    "content_kinds": [
        {"code": code, "name": CONTENT_KIND_NAMES[code], "source": SRC_ISDCF}
        for code in CONTENT_KIND_CODES
    ],
    "package_types": [
        {"code": "OV", "name": "Original Version",
         "description": "Always contains a complete feature or package; the folder/PKL name is taken from the OV.",
         "source": "https://www.isdcf.com/registry/pkgtypes/"},
        {"code": "VF", "name": "Version File",
         "description": "Usually a partial feature (subtitles, dub, immersive audio) that references its OV.",
         "source": "https://www.isdcf.com/registry/pkgtypes/"},
    ],
    "aspect_ratios": [
        {"code": "F", "description": "Flat 1.85:1", "source": SRC_DCNC},
        {"code": "S", "description": "Scope 2.39:1", "source": SRC_DCNC},
        {"code": "F-133", "description": "Flat container 1.33:1", "source": SRC_DCNC},
        {"code": "F-166", "description": "Flat container 1.66:1", "source": SRC_DCNC},
        {"code": "F-178", "description": "Flat container 1.78:1", "source": SRC_DCNC},
        {"code": "F-190", "description": "Flat container 1.90:1", "source": SRC_DCNC},
        {"code": "F-200", "description": "Flat container 2.00:1", "source": SRC_DCNC},
        {"code": "S-220", "description": "Scope container 2.20:1", "source": SRC_DCNC},
        {"code": "S-266", "description": "Scope container 2.66:1", "source": SRC_DCNC},
        {"code": "C", "description": "Full container (not recommended)", "source": SRC_DCNC},
    ],
    "resolution_containers": [
        {"code": "2K", "container": "2K Flat 1998x1080", "source": SRC_DCNC},
        {"code": "2K", "container": "2K Scope 2048x858", "source": SRC_DCNC},
        {"code": "4K", "container": "4K Flat 3996x2160", "source": SRC_DCNC},
        {"code": "4K", "container": "4K Scope 4096x1716", "source": SRC_DCNC},
    ],
    "audio_configs": [
        {"code": code, "source": "https://www.isdcf.com/registry/audioconfigs/"}
        for code in AUDIO_CONFIGS
    ],
    "territory_rating_codes": [
        {"code": code, "source": SRC_ISDCF} for code in TERRITORY_CODES
    ],
    "studio_codes": [
        {"code": code, "source": SRC_ISDCF} for code in STUDIO_CODES
    ],
    "facility_codes": [
        {"code": code, "source": SRC_ISDCF} for code in FACILITY_CODES
    ],
    "server_models": [
        {"model": model, "dci_compliant": True,
         "max_resolution": "4K" if ("IMS3000" in model or "ICMP" in model or "ACP" in model or "SX-3000" in model or "IMB-S3" in model or "LMT-300" in model) else "2K",
         "source": SRC_ISDCF}
        for model in SERVER_MODELS
    ],
    "deadline_categories": [
        {"category": code, "source": SRC_ISDCF} for code in DEADLINE_CATEGORIES
    ],
    "kdm_types": [
        {"code": "exhibition", "description": "Targets a media block; the only type that counts toward playdate coverage.", "source": SRC_KDM},
        {"code": "d_kdm", "description": "Distribution KDM; targets the trusted device at the fulfillment entity and carries no booking obligation.", "source": SRC_KDM},
    ],
    "forensic_marking_modes": [
        {"code": "always", "description": "Real-time forensic marking by a DCI-compliant media block (default).", "source": SRC_KDM},
        {"code": "selective", "description": "Mark selected audio channels so non-audio payload such as motion-seat data is left intact.", "source": SRC_KDM},
        {"code": "none", "description": "Leave picture and sound untouched, e.g. for a premiere.", "source": SRC_KDM},
    ],
    "delivery_methods": [
        {"code": "drive", "description": "Physical CRU/drive shipment; requires a tracking number.", "source": SRC_KDM},
        {"code": "satellite", "description": "Satellite delivery network.", "source": SRC_KDM},
        {"code": "e_delivery", "description": "Electronic transfer or secure cloud delivery.", "source": SRC_KDM},
    ],
}

_TIMEZONE_UTC_OFFSETS = {
    "America/New_York": -4.0,
    "America/Chicago": -5.0,
    "America/Denver": -6.0,
    "America/Los_Angeles": -7.0,
    "America/Vancouver": -7.0,
    "America/Toronto": -4.0,
    "Europe/London": 1.0,
    "Europe/Paris": 2.0,
    "Europe/Berlin": 2.0,
    "UTC": 0.0,
    "Etc/UTC": 0.0,
    "Asia/Tokyo": 9.0,
}

# --------------------------------------------------------------------------------------
# generic helpers
# --------------------------------------------------------------------------------------
_TITLE_RE = re.compile(r"^[A-Za-z0-9]{1,15}$")
_CONTENT_TYPE_RE = re.compile(r"^([A-Z]{3})(?:-([A-Za-z0-9]{1,3}))?$")
_DATE_RE = re.compile(r"^\d{8}$")
_HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_EIDR_RE = re.compile(r"^10\.5240/[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-Z]$")

_FIELD_NAMES = [
    "title", "content_type", "aspect_ratio", "language", "territory_rating", "audio_config",
    "resolution", "studio_code", "date", "facility_code", "standard", "package_type",
]


def _as_dt(value) -> Optional[datetime]:
    """Parse an ISO date or date-time into an aware UTC datetime; None when unparsable."""
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _as_date(value) -> Optional[date]:
    parsed = _as_dt(value)
    return parsed.date() if parsed is not None else None


def _fmt_dt(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_date(day: date) -> str:
    return day.isoformat()


def _norm(text) -> str:
    return str(text).strip().upper() if text is not None else ""


def _stable_number(text: str) -> int:
    total = 7
    for char in text:
        total = (total * 31 + ord(char)) % 100000
    return total


def _stable_hex(text: str, length: int = 40) -> str:
    """Deterministic hex digest of the seed; every character of the seed affects the result."""
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
    while len(digest) < length:
        digest += hashlib.sha1(digest.encode("utf-8")).hexdigest()
    return digest[:length]


def _stable_uuid(seed: str) -> str:
    """Deterministic RFC-4122-shaped (version 4) UUID derived from the full seed."""
    raw = _stable_hex(seed, 32)
    variant = "89ab"[int(raw[16], 16) % 4]
    return f"{raw[0:8]}-{raw[8:12]}-4{raw[13:16]}-{variant}{raw[17:20]}-{raw[20:32]}"


def _valid_territory(text: str) -> bool:
    if not text:
        return False
    if text in TERRITORY_CODES:
        return True
    parts = text.split("-")
    for length in range(len(parts), 0, -1):
        if "-".join(parts[:length]) in TERRITORY_CODES:
            return True
    return False


def _sundays_between(start: Optional[date], end: Optional[date]) -> List[date]:
    if start is None or end is None or end < start:
        return []
    days: List[date] = []
    cursor = start
    while cursor <= end:
        if cursor.weekday() == 6:
            days.append(cursor)
        cursor = cursor + timedelta(days=1)
    return days


def _parse_dcpc(name: str) -> dict:
    """Parse an ISDCF Digital Cinema Naming Convention string; never raises."""
    text = name if isinstance(name, str) else ""
    fields = text.split("_") if text else []
    parsed = {
        "title": None, "content_type": None, "content_type_base": None, "version_number": None,
        "aspect_ratio": None, "language": None, "audio_language": None,
        "subtitle_languages": [], "subtitles_burned_in": False, "territory_rating": None,
        "audio_config": None, "resolution": None, "studio_code": None, "date": None,
        "facility_code": None, "standard": None, "package_type": None,
    }
    violations: List[dict] = []

    def add(field: str, code: str, message: str) -> None:
        violations.append({"field": field, "code": code, "message": message})

    placeholder_message = (
        "Fields are never eliminated. Use the placeholders NULL (studio) or NUL (facility) "
        "and a territory code of INT when no specific territory applies."
    )

    if fields:
        parsed["title"] = fields[0]
        if fields[0] == "":
            add("title", "FIELD_CANNOT_BE_ELIMINATED", placeholder_message)
        elif not _TITLE_RE.match(fields[0]):
            add("title", "TITLE_INVALID_CHARS",
                "The title may contain letters and numbers only, in CamelCase, and is limited "
                f"to 15 characters; '{fields[0]}' is not a valid title.")
    if len(fields) > 1:
        parsed["content_type"] = fields[1]
        match = _CONTENT_TYPE_RE.match(fields[1])
        if match is None or match.group(1) not in CONTENT_KIND_CODES:
            add("content_type", "CONTENT_TYPE_INVALID",
                f"'{fields[1]}' is not a registered content type code such as FTR, TLR or SHR.")
        else:
            parsed["content_type_base"] = match.group(1)
            parsed["version_number"] = match.group(2)
    if len(fields) > 2:
        parsed["aspect_ratio"] = fields[2]
        if fields[2] not in ASPECT_RATIOS:
            add("aspect_ratio", "ASPECT_RATIO_INVALID",
                f"'{fields[2]}' is not one of F, S, F-133, F-166, F-178, F-190, F-200, S-220, S-266 or C.")
    if len(fields) > 3:
        tokens = fields[3].split("-") if fields[3] else []
        parsed["language"] = fields[3]
        if tokens:
            parsed["audio_language"] = tokens[0]
        subs = [tok for tok in tokens[1:] if len(tok) == 2 and tok.isalpha() and tok != "CCAP"]
        parsed["subtitle_languages"] = subs
        parsed["subtitles_burned_in"] = "BI" in tokens
        if not tokens or len(tokens[0]) != 2 or not tokens[0].isalpha():
            add("language", "LANGUAGE_INVALID",
                f"'{fields[3]}' is not an ISDCF language field of the form XX-XX[+XX].")
        else:
            parsed["language"] = "-".join([tokens[0]] + subs)
    if len(fields) > 4:
        parsed["territory_rating"] = fields[4]
        if not _valid_territory(fields[4]):
            add("territory_rating", "FIELD_CANNOT_BE_ELIMINATED", placeholder_message)
    if len(fields) > 5:
        parsed["audio_config"] = fields[5]
        if fields[5] not in AUDIO_CONFIGS:
            add("audio_config", "AUDIO_CONFIG_INVALID",
                f"'{fields[5]}' is not a registered audio configuration.")
    if len(fields) > 6:
        parsed["resolution"] = fields[6]
        if fields[6] not in RESOLUTIONS:
            add("resolution", "RESOLUTION_INVALID", f"'{fields[6]}' must be 2K or 4K.")
    if len(fields) > 7:
        parsed["studio_code"] = fields[7]
        if fields[7] not in STUDIO_CODES:
            add("studio_code", "STUDIO_CODE_INVALID",
                f"'{fields[7]}' is not a registered studio code; use NULL when no studio applies.")
    if len(fields) > 8:
        parsed["date"] = fields[8]
        if not _DATE_RE.match(fields[8]):
            add("date", "DATE_INVALID", f"'{fields[8]}' must be a YYYYMMDD date.")
    if len(fields) > 9:
        parsed["facility_code"] = fields[9]
        if fields[9] not in FACILITY_CODES:
            add("facility_code", "FACILITY_CODE_INVALID",
                f"'{fields[9]}' is not a registered facility code; use NUL when no facility applies.")
    if len(fields) > 10:
        parsed["standard"] = fields[10]
        if fields[10] not in STANDARDS:
            add("standard", "STANDARD_INVALID", f"'{fields[10]}' must be SMPTE or IOP.")
    if len(fields) > 11:
        parsed["package_type"] = fields[11]
        if fields[11] not in PACKAGE_TYPES:
            add("package_type", "PACKAGE_TYPE_INVALID", f"'{fields[11]}' must be OV or VF.")

    if len(fields) != 12:
        index = min(max(len(fields) - 1, 0), 11)
        add(_FIELD_NAMES[index], "FIELD_COUNT_MISMATCH",
            f"Expected 12 underscore-separated fields, found {len(fields)}; "
            "downstream software counts fields positionally.")

    return {
        "parsed": parsed,
        "fields_valid": len(violations) == 0,
        "field_count": len(fields),
        "violations": violations,
    }


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------
class DistributorProfile(BaseModel):
    """Account-level seed holding the distributor's registry and signing identity."""

    distributor_name: str = Field(default="Lantern Row Pictures", description="Distributor of record.")
    eidr_party_id: str = Field(
        default="10.5240/8C41-2B7E-5A93-D0F6-1E28-K",
        description="Party DOI in the form 10.5240/XXXX-XXXX-XXXX-XXXX-XXXX-X registered with EIDR.",
    )
    studio_code: str = Field(
        default="LRP", description="ISDCF studio code placed in field 8 of every DCP name; NULL when no studio applies."
    )
    facility_code: str = Field(
        default="LRD", description="ISDCF facility code of exactly 3 characters, or NUL, placed in field 10."
    )
    kdm_signer_subject: str = Field(
        default="CN=Lantern Row Pictures KDM Signer,O=Lantern Row Pictures,dnQualifier=9a4c17be0d2f83915a6c04e7b81d30f2c6a9e540",
        description="X.509 SubjectName stamped into every issued KDM as signed_by.",
    )
    kdm_signer_thumbprint: str = Field(
        default="9a4c17be0d2f83915a6c04e7b81d30f2c6a9e540",
        description="SHA-1 thumbprint (40 hex characters) of the KDM signer certificate.",
    )
    fulfillment_facility: str = Field(
        default="Meridian Cinema Services", description="Neutral facility that re-issues exhibition KDMs from the D-KDM."
    )
    default_territory_code: str = Field(
        default="INT", description="Territory placed in field 5 of a DCP name when none is supplied."
    )
    currency: str = Field(default="USD", description="ISO-4217 currency the desk reports box office in.")
    policy_windows: Dict[str, int] = Field(
        default_factory=lambda: {
            "dcp_delivery_lead_days": 14,
            "dcp_ingest_lead_days": 2,
            "kdm_issue_lead_days": 2,
            "kdm_window_grace_hours": 6,
            "kdm_default_window_days": 7,
            "kdm_max_window_days": 30,
            "booking_confirmation_lead_days": 7,
            "holdover_decision_days_before_end": 3,
            "shipment_transit_days": 3,
            "box_office_report_days_after_week_end": 3,
            "on_account_payment_days_after_week_start": 21,
            "film_rental_settlement_days_after_run": 30,
            "certificate_warning_days": 90,
        },
        description="Negotiated lead times every derived clock reads.",
    )
    today: str = Field(
        default="2026-10-05",
        description="ISO-8601 simulated current date; basis of every hours_remaining and of the in_release transition.",
    )


class Feature(BaseModel):
    """The title as an audiovisual work, with its registry identity."""

    id: str = Field(default="", description="Desk identifier in the form feat_*.")
    title: str = Field(default="Untitled", min_length=1, max_length=120, description="Working title, 1-120 characters.")
    eidr_id: str = Field(default="", description="Unique EIDR content DOI.")
    content_kind: str = Field(default="FTR", description="ISDCF content type asserted by the feature (FTR, TLR, SHR, ...).")
    runtime_minutes: int = Field(default=90, gt=0, description="Runtime greater than 0; drives playdate show counts.")
    original_language: str = Field(default="EN", description="ISDCF language code, uppercase.")
    native_aspect_ratio: str = Field(default="2.39", description="Native ratio such as 1.85, 2.39 or 2.00.")
    distributor_share_default_pct: float = Field(
        default=45.0, ge=0, le=100, description="Default film-hire percentage for this title, 0-100."
    )
    state: str = Field(default="registered", description="registered -> in_release -> closed.")
    release_window_ids: List[str] = Field(default_factory=list, description="Derived list of windows opened for the title.")


class ReleaseWindow(BaseModel):
    """The dated theatrical commitment in a territory."""

    id: str = Field(default="", description="Desk identifier in the form win_*.")
    feature_id: str = Field(default="", description="Owning Feature id.")
    name: str = Field(default="Release", description="Window label, e.g. Domestic wide.")
    territory: str = Field(default="INT", description="Playing territory from territory_rating_codes; INT allowed.")
    release_type: str = Field(default="wide", description="wide, limited, exclusive or event.")
    window_start: str = Field(default="", description="ISO date of the first playdate day.")
    window_end: str = Field(default="", description="ISO date of the last contracted playdate day.")
    minimum_screens: int = Field(default=0, ge=0, description="Wide-release screen obligation, at least 0.")
    holdover_allowed: bool = Field(default=True, description="Whether bookings in this window may be extended.")
    status: str = Field(default="planned", description="planned -> booking_open -> booked -> in_release -> closed.")


class Composition(BaseModel):
    """One playable composition (CPL) addressed by KDMs and described by a DCP name."""

    id: str = Field(default="", description="Desk identifier in the form cpl_*.")
    feature_id: str = Field(default="", description="Owning Feature id.")
    cpl_uuid: str = Field(default="", description="RFC 4122 UUID, unique; the composition identifier carried in every KDM.")
    content_title_text: str = Field(default="", description="The ISDCF DCNC name, verbatim in //ContentTitleText.")
    full_content_title_text: str = Field(default="", description="Plain human title for //CompositionMetadataAsset//FullContentTitleText.")
    composition_metadata_asset: Dict[str, str] = Field(
        default_factory=lambda: {"language": "en", "content_kind": "feature", "version_number": "1"},
        description="{language, content_kind, version_number} projection of the 469-16/2014 CPL metadata asset.",
    )
    content_kind: str = Field(default="FTR", description="DCNC content type base (FTR, TLR, ...).")
    version_number: str = Field(default="1", description="DCNC version sub-field such as 1, 7 or A.")
    aspect_ratio: str = Field(default="S", description="Container and fitted ratio, one of aspect_ratios.")
    language: str = Field(default="EN-XX", description="ISDCF language field XX-XX[+XX].")
    territory_rating: str = Field(default="INT", description="DCNC field 5 value from territory_rating_codes.")
    audio_config: str = Field(default="51", description="DCNC field 6 value from audio_configs.")
    resolution: str = Field(default="2K", description="2K or 4K; DCNC field 7.")
    standard: str = Field(default="SMPTE", description="SMPTE or IOP; DCNC field 11.")
    package_type: str = Field(default="OV", description="OV (complete original version) or VF (supplement referencing its OV).")
    referenced_ov_id: Optional[str] = Field(default=None, description="OV this VF supplements; required when package_type is VF.")
    encrypted: bool = Field(default=True, description="Whether the composition is encrypted and requires KDMs and essence key ids.")
    essence_key_ids: List[str] = Field(default_factory=list, description="UUID key identifiers matched by the media block.")
    state: str = Field(default="validated", description="draft -> validated -> packaged -> distributed -> retired.")
    created_at: str = Field(default="", description="ISO date-time of creation.")


class DcpPackage(BaseModel):
    """The shippable folder (asset map + PKL + one or more CPLs) a Shipment references."""

    id: str = Field(default="", description="Desk identifier in the form dcp_*.")
    dcp_name: str = Field(default="", description="The DCNC name, which is also the folder and PKL name.")
    composition_ids: List[str] = Field(default_factory=list, description="Non-empty list of CPLs in the package.")
    primary_composition_id: str = Field(default="", description="The CPL the name is taken from; must be a member of composition_ids.")
    size_bytes: int = Field(default=1, gt=0, description="Package size in bytes, greater than 0.")
    package_hash: str = Field(default="", description="Hex integrity digest of the package.")
    state: str = Field(default="released", description="assembled -> released -> superseded.")
    created_at: str = Field(default="", description="ISO date-time of assembly.")


class Site(BaseModel):
    """The cinema the desk books, mirroring the exhibitor's site record."""

    id: str = Field(default="", description="Desk identifier in the form site_*.")
    exhibitor_site_id: str = Field(default="", description="Exhibitor-side site id as a string.")
    name: str = Field(default="", description="Cinema name.")
    exhibitor: str = Field(default="", description="Operating company.")
    circuit: str = Field(default="", description="Chain the site belongs to; read by the terms_as_circuit film-hire method.")
    city: str = Field(default="", description="City and region of the cinema.")
    territory: str = Field(default="INT", description="Playing territory, one of territory_rating_codes.")
    timezone: str = Field(default="UTC", description="IANA timezone; show times are local while KDM windows are UTC.")
    screen_ids: List[str] = Field(default_factory=list, description="Derived list of screens at the site.")
    booking_ids: List[str] = Field(default_factory=list, description="Derived list of bookings at the site.")


class Screen(BaseModel):
    """The bookable auditorium and its playback device."""

    id: str = Field(default="", description="Desk identifier in the form scr_*.")
    site_id: str = Field(default="", description="Owning Site id.")
    exhibitor_screen_id: int = Field(default=0, description="Exhibitor-side screen id.")
    name: str = Field(default="", description="Exhibitor screen name, e.g. Screen 1.")
    screen_number: str = Field(default="", description="Exhibitor screen number.")
    has_custom_layout: bool = Field(default=False, description="Whether the auditorium has a custom seat layout.")
    total_seats: int = Field(default=0, ge=0, description="Total seats, at least 0.")
    house_seats: int = Field(default=0, ge=0, description="House seats, at least 0; required for methods deducting house costs.")
    wheelchair_seats: int = Field(default=0, ge=0, description="Wheelchair seats, at least 0.")
    supported_audio_configs: List[str] = Field(default_factory=lambda: ["51"], description="Audio configurations the media block can render.")
    resolution_capability: str = Field(default="2K", description="2K or 4K container the media block can play.")
    supports_3d: bool = Field(default=False, description="Whether the screen can play 3D.")
    server_vendor: str = Field(default="", description="Media block vendor.")
    server_model: str = Field(default="", description="Media block model from server_models.")
    server_serial: str = Field(default="", description="Media block serial number.")
    certificate_ids: List[str] = Field(default_factory=list, description="Derived list of certificates registered for this screen.")
    has_active_certificate: bool = Field(default=False, description="Derived; true only when an unexpired certificate is registered.")


class ServerCertificate(BaseModel):
    """The media block's digital-cinema certificate; its thumbprint is the KDM recipient identity."""

    id: str = Field(default="", description="Desk identifier in the form cert_*.")
    screen_id: str = Field(default="", description="Owning Screen id.")
    subject_name: str = Field(default="", description="X.509 SubjectName, carried into the KDM as recipient_subject_name.")
    dn_qualifier: str = Field(default="", description="40 hex characters; ST 430-2 requires it to equal the public-key thumbprint.")
    thumbprint: str = Field(default="", description="SHA-1 hash of the media block public key; the KDM recipient identifier.")
    issuer: str = Field(default="", description="Certificate issuer distinguished name.")
    serial_number: str = Field(default="", description="X.509 serial number.")
    not_before: str = Field(default="", description="ISO date-time the certificate becomes valid.")
    not_after: str = Field(default="", description="ISO date-time after which KDM issuance is refused.")
    is_valid: bool = Field(default=False, description="Derived; true when not_before is on or before today and today is on or before not_after.")
    registered_at: str = Field(default="", description="ISO date-time of registration.")


class Booking(BaseModel):
    """The commercial contract with an exhibitor for a screen and a run of weeks."""

    id: str = Field(default="", description="Desk identifier in the form bkg_*.")
    exhibitor_ref: str = Field(default="", description="Exhibitor's own booking number.")
    site_id: str = Field(default="", description="Site the booking is made at.")
    screen_id: str = Field(default="", description="Screen booked; must belong to site_id.")
    release_window_id: str = Field(default="", description="ReleaseWindow being programmed.")
    feature_id: str = Field(default="", description="Title booked.")
    composition_id: str = Field(default="", description="Validated or packaged CPL of that feature being played.")
    playdate_start: str = Field(default="", description="ISO date of the first playdate, inside the release window.")
    playdate_end: str = Field(default="", description="ISO date of the last contracted playdate.")
    weeks_booked: int = Field(default=1, ge=1, description="Contracted weeks, at least 1.")
    holdover_weeks: int = Field(default=0, ge=0, description="Extensions granted, at least 0, default 0.")
    shows_per_day: int = Field(default=4, ge=1, description="Programming density, at least 1, default 4.")
    film_hire_method: str = Field(default="distributor_percentage", description="Settlement method, one of film_hire_methods.")
    distributor_share_pct: Optional[float] = Field(default=None, ge=0, le=100, description="Aggregate distributor share percentage, 0-100, nullable.")
    weekly_share_pct: List[float] = Field(default_factory=list, description="Variable weekly percentage ladder, at most 10 entries.")
    distributor_minimum_amount: Optional[float] = Field(default=None, ge=0, description="Guarantee floor, at least 0, nullable.")
    min_ticket_price: Optional[float] = Field(default=None, ge=0, description="Per-capita guarantee basis, at least 0, nullable.")
    deduct_house_costs: bool = Field(default=False, description="Whether film hire is computed after deducting house costs.")
    status: str = Field(default="submitted", description="draft -> submitted -> confirmed -> played -> closed, plus terminal declined.")
    submitted_at: str = Field(default="", description="ISO date-time of submission.")
    confirmed_at: Optional[str] = Field(default=None, description="ISO date-time of confirmation, null until confirm_booking.")
    decline_reason: Optional[str] = Field(default=None, description="Populated when the booking is declined.")


class Kdm(BaseModel):
    """The signed, per-device, time-boxed key envelope addressed to one media block."""

    id: str = Field(default="", description="Desk identifier in the form kdm_*.")
    kdm_type: str = Field(default="exhibition", description="exhibition (targets a media block) or d_kdm (targets the fulfillment facility).")
    booking_id: str = Field(default="", description="Authorising booking, which must be confirmed or played for an exhibition KDM.")
    composition_id: str = Field(default="", description="Composition addressed.")
    cpl_uuid: str = Field(default="", description="Must equal Composition.cpl_uuid.")
    screen_id: str = Field(default="", description="Target screen.")
    recipient_thumbprint: str = Field(default="", description="Recipient identifier; must match a registered certificate thumbprint on that screen.")
    recipient_subject_name: str = Field(default="", description="Recipient subject name carried in the KDM.")
    not_valid_before: str = Field(default="", description="ContentKeysNotValidBefore in UTC.")
    not_valid_after: str = Field(default="", description="ContentKeysNotValidAfter in UTC.")
    validity_days: float = Field(default=0.0, ge=0, description="Derived length of the validity window in days.")
    key_ids: List[str] = Field(default_factory=list, description="Key identifiers carried; must equal Composition.essence_key_ids when encrypted.")
    forensic_marking: str = Field(default="always", description="always, selective or none; default always.")
    signature_algorithm: str = Field(
        default="http://www.w3.org/2001/04/xmldsig-more#rsa-sha256", description="XML-signature profile."
    )
    signed_by: str = Field(default="", description="Signer, equal to DistributorProfile.kdm_signer_subject.")
    covers_playdate: bool = Field(default=False, description="Derived; true when the window spans every playdate in the booking.")
    state: str = Field(default="issued", description="issued -> delivered -> active -> expired, or revoked.")
    issued_at: str = Field(default="", description="ISO date-time of issuance.")
    revoke_reason: Optional[str] = Field(default=None, description="Reason recorded when the KDM is revoked.")


class Shipment(BaseModel):
    """Transport of a released DCP package to a site, plus receipt and ingest proof."""

    id: str = Field(default="", description="Desk identifier in the form shp_*.")
    dcp_package_id: str = Field(default="", description="Package shipped, which must be released.")
    site_id: str = Field(default="", description="Destination site.")
    booking_ids: List[str] = Field(default_factory=list, description="Bookings the package serves; each must be confirmed and at the destination site.")
    method: str = Field(default="e_delivery", description="drive, satellite or e_delivery.")
    tracking_number: Optional[str] = Field(default=None, description="Carrier reference, required for drive shipments.")
    shipped_at: str = Field(default="", description="ISO date-time of dispatch.")
    expected_arrival: str = Field(default="", description="ISO date equal to shipped_at plus shipment_transit_days.")
    received_at: Optional[str] = Field(default=None, description="Exhibitor receipt date-time, null until recorded.")
    ingested_at: Optional[str] = Field(default=None, description="Date-time the DCP was loaded into the media block.")
    ingested_verified: bool = Field(default=False, description="True only when record_delivery_receipt is called with an ingest confirmation.")
    state: str = Field(default="created", description="created -> in_transit -> received -> ingested, or failed.")


class BoxOfficeReport(BaseModel):
    """The exhibitor's weekly statement of admissions and gross."""

    id: str = Field(default="", description="Desk identifier in the form bor_*.")
    booking_id: str = Field(default="", description="Booking reported, which must be confirmed or played.")
    week_ending: str = Field(default="", description="ISO date of a Sunday inside the playdate range.")
    admissions: int = Field(default=0, ge=0, description="Tickets sold, at least 0.")
    gross_receipts: float = Field(default=0.0, ge=0, description="Box-office gross, at least 0.")
    currency: str = Field(default="USD", description="ISO-4217 code, which must match the desk's currency.")
    average_ticket_price: float = Field(default=0.0, ge=0, description="Derived as gross_receipts divided by admissions.")
    film_rental_due: float = Field(default=0.0, ge=0, description="Derived film hire for the week from the booking's film_hire_method.")
    reported_at: str = Field(default="", description="ISO date-time the report was recorded.")
    status: str = Field(default="received", description="expected, received, late or settled.")


class DistributionDeadline(BaseModel):
    """A single dated obligation; computed per call and never stored."""

    deadline_id: str = Field(default="", description="Identifier in the form DDL-#####.")
    entity_ref: str = Field(default="", description="Object carrying the clock (feat_, win_, cpl_, bkg_, kdm_, shp_, cert_, bor_).")
    feature_id: Optional[str] = Field(default=None, description="Feature scope; nullable.")
    window_id: Optional[str] = Field(default=None, description="Window scope; nullable.")
    booking_id: Optional[str] = Field(default=None, description="Booking scope; nullable.")
    category: str = Field(default="kdm_issue", description="One of deadline_categories.")
    obligation: str = Field(default="", description="Human-readable required action.")
    basis_field: str = Field(default="", description="Field the clock is measured from.")
    basis_at: str = Field(default="", description="Clock start.")
    due_at: str = Field(default="", description="Due moment.")
    hours_remaining: float = Field(default=0.0, description="Hours until due; negative means overdue.")
    status: str = Field(default="upcoming", description="upcoming, due_soon, overdue, met, missed, expired or waived.")
    consequence: str = Field(default="", description="What breaks if the obligation is missed.")
    source: str = Field(default="", description="Authoritative URL for the rule.")


class DistributionEvent(BaseModel):
    """Append-only internal ledger entry proving a state advance landed."""

    event_id: str = Field(default="", description="Identifier in the form evt_*.")
    feature_id: Optional[str] = Field(default=None, description="Feature scope; nullable.")
    window_id: Optional[str] = Field(default=None, description="Window scope; nullable.")
    booking_id: Optional[str] = Field(default=None, description="Booking scope; nullable.")
    type: str = Field(default="", description="Closed list of event types.")
    created_at: str = Field(default="", description="Event date-time.")
    payload_ref: str = Field(default="", description="Id of the object recorded.")


def _default_sites() -> Dict[str, Site]:
    return {
        "site_belmont": Site(
            id="site_belmont", exhibitor_site_id="41", name="Belmont Cinema",
            exhibitor="Belmont Film Co.", circuit="Belmont", city="Portland, ME",
            territory="US-R", timezone="America/New_York",
            screen_ids=["scr_bel_1", "scr_bel_2", "scr_bel_3", "scr_bel_4"],
        ),
        "site_unionhall": Site(
            id="site_unionhall", exhibitor_site_id="77", name="Union Hall 6",
            exhibitor="Union Hall Theatres", circuit="Union Hall", city="Albany, NY",
            territory="US-R", timezone="America/New_York",
            screen_ids=["scr_uh_1", "scr_uh_2", "scr_uh_3", "scr_uh_4", "scr_uh_5", "scr_uh_6"],
        ),
    }


def _default_screens() -> Dict[str, Screen]:
    rows = [
        ("scr_bel_1", "site_belmont", 1, "Screen 1", "1", True, 118, 3, 2,
         ["51", "51-HI-VI", "71"], "4K", False, "Dolby", "IMS3000", "IMS3-2231-8891", ["cert_1"]),
        ("scr_bel_2", "site_belmont", 2, "Screen 2", "2", False, 96, 2, 2,
         ["51", "71"], "2K", False, "Barco", "ICMP", "ICMP-4410-2233", ["cert_2"]),
        ("scr_bel_3", "site_belmont", 3, "Screen 3", "3", False, 64, 2, 1,
         ["51"], "2K", True, "GDC", "SX-3000", "SX3-9911-2210", []),
        ("scr_bel_4", "site_belmont", 4, "Screen 4", "4", True, 210, 4, 4,
         ["51", "51-HI-VI", "71", "71-ATMOS"], "4K", False, "Dolby", "IMS3000", "IMS3-2231-8892", []),
        ("scr_uh_1", "site_unionhall", 1, "Screen 1", "1", True, 142, 3, 3,
         ["51", "51-HI-VI"], "4K", False, "Dolby", "IMS2000", "IMS2-7712-1120", ["cert_3"]),
        ("scr_uh_2", "site_unionhall", 2, "Screen 2", "2", False, 110, 2, 2,
         ["51", "71"], "2K", False, "Doremi", "DCP-2K4", "DRM-4410-9911", ["cert_4"]),
        ("scr_uh_3", "site_unionhall", 3, "Screen 3", "3", False, 88, 2, 2,
         ["51"], "2K", False, "Qube", "XP-D", "QUB-2210-4411", []),
        ("scr_uh_4", "site_unionhall", 4, "Screen 4", "4", False, 76, 1, 1,
         ["51", "ATMOS"], "2K", False, "Barco", "Alchemy ACP", "ACP-3311-8890", []),
        ("scr_uh_5", "site_unionhall", 5, "Screen 5", "5", True, 190, 4, 3,
         ["51", "71", "71-HI-VI"], "4K", True, "Christie", "Solaria", "CHR-8811-2210", []),
        ("scr_uh_6", "site_unionhall", 6, "Screen 6", "6", False, 58, 1, 1,
         ["51"], "2K", False, "NEC", "NC1000C", "NEC-5510-2210", []),
    ]
    screens: Dict[str, Screen] = {}
    for (sid, site, esid, name, number, custom, total, house, wheel, audio,
         resolution, three_d, vendor, model, serial, certs) in rows:
        screens[sid] = Screen(
            id=sid, site_id=site, exhibitor_screen_id=esid, name=name, screen_number=number,
            has_custom_layout=custom, total_seats=total, house_seats=house, wheelchair_seats=wheel,
            supported_audio_configs=list(audio), resolution_capability=resolution,
            supports_3d=three_d, server_vendor=vendor, server_model=model, server_serial=serial,
            certificate_ids=list(certs), has_active_certificate=bool(certs),
        )
    return screens


def _default_certificates() -> Dict[str, ServerCertificate]:
    rows = [
        ("cert_1", "scr_bel_1", "CN=Dolby-IMS3000-22318891,OU=Belmont Cinema,O=Belmont Film Co.",
         "3f5a1c9e0b7d4628a1f0c3d9e8b7a6540c1d2e3f", "5E:11:22:3A:44:0F", "2026-09-18T14:02:00Z"),
        ("cert_2", "scr_bel_2", "CN=Barco-ICMP-44102233,OU=Belmont Cinema,O=Belmont Film Co.",
         "8b1de4a70c92f3156ea80d2c47b9f0135c6d7e28", "6A:22:33:4B:55:10", "2026-09-18T14:05:00Z"),
        ("cert_3", "scr_uh_1", "CN=Dolby-IMS2000-77121120,OU=Union Hall 6,O=Union Hall Theatres",
         "c41f8a2b63d907e5a1b4c86d02f3e5987a0b1c2d", "7B:33:44:5C:66:21", "2026-09-20T10:11:00Z"),
        ("cert_4", "scr_uh_2", "CN=Doremi-DCP2K4-4410991,OU=Union Hall 6,O=Union Hall Theatres",
         "2e7c5d918b3f4067a8d59c13e7b0a4f62c8d1e30", "8C:44:55:6D:77:32", "2026-09-20T10:14:00Z"),
    ]
    certs: Dict[str, ServerCertificate] = {}
    for cid, screen_id, subject, thumb, serial, registered in rows:
        certs[cid] = ServerCertificate(
            id=cid, screen_id=screen_id, subject_name=subject, dn_qualifier=thumb,
            thumbprint=thumb, issuer="CN=Dolby D-Cinema Intermediate CA,O=Dolby Laboratories",
            serial_number=serial, not_before="2024-08-01T00:00:00Z",
            not_after="2029-07-31T23:59:59Z", is_valid=True, registered_at=registered,
        )
    return certs


class TheatricalReleaseDistributionDeskState(BaseModel):
    """Complete state of the theatrical distribution desk."""

    current_time: str = Field(default="2026-10-05T09:00:00Z", description="Current simulation time as an ISO-8601 string.")
    profile: DistributorProfile = Field(default_factory=DistributorProfile, description="Account-level distributor profile.")
    features: Dict[str, Feature] = Field(default_factory=dict, description="Titles, keyed by feature id.")
    release_windows: Dict[str, ReleaseWindow] = Field(default_factory=dict, description="Release windows, keyed by window id.")
    compositions: Dict[str, Composition] = Field(default_factory=dict, description="CPLs, keyed by composition id.")
    dcp_packages: Dict[str, DcpPackage] = Field(default_factory=dict, description="DCP packages, keyed by package id.")
    sites: Dict[str, Site] = Field(default_factory=_default_sites, description="Cinemas, keyed by site id.")
    screens: Dict[str, Screen] = Field(default_factory=_default_screens, description="Screens, keyed by screen id.")
    certificates: Dict[str, ServerCertificate] = Field(default_factory=_default_certificates, description="Media-block certificates, keyed by certificate id.")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="Bookings, keyed by booking id.")
    kdms: Dict[str, Kdm] = Field(default_factory=dict, description="Key delivery messages, keyed by KDM id.")
    shipments: Dict[str, Shipment] = Field(default_factory=dict, description="Shipments, keyed by shipment id.")
    box_office_reports: Dict[str, BoxOfficeReport] = Field(default_factory=dict, description="Weekly box-office reports, keyed by report id.")
    events: Dict[str, DistributionEvent] = Field(default_factory=dict, description="Append-only distribution event ledger, keyed by event id.")
    counters: Dict[str, int] = Field(
        default_factory=lambda: {
            "feat": 1, "win": 1, "cpl": 1, "dcp": 1, "cert": 5, "bkg": 1,
            "kdm": 1, "shp": 1, "bor": 1, "evt": 1,
        },
        description="Deterministic id allocators, one next-number per collection.",
    )


DATABASE_SCHEMA = [
    DistributorProfile,
    Feature,
    ReleaseWindow,
    Composition,
    DcpPackage,
    Site,
    Screen,
    ServerCertificate,
    Booking,
    Kdm,
    Shipment,
    BoxOfficeReport,
    DistributionDeadline,
    DistributionEvent,
    TheatricalReleaseDistributionDeskState,
]

# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/profile",
        "/sites", "/screens", "/certificates",
        "/features", "/release_windows", "/compositions", "/dcp_packages",
        "/bookings", "/kdms", "/shipments", "/box_office_reports", "/events",
    ],
    "advance": [
        "/features", "/release_windows", "/compositions", "/dcp_packages",
        "/certificates", "/bookings", "/kdms", "/shipments", "/box_office_reports", "/events",
    ],
    "protected": [
        "/profile/distributor_name", "/profile/eidr_party_id", "/profile/studio_code",
        "/profile/facility_code", "/profile/kdm_signer_subject", "/profile/kdm_signer_thumbprint",
        "/profile/fulfillment_facility", "/profile/today", "/profile/policy_windows",
        "/profile/currency", "/current_time", "/counters",
    ],
    "collections": {
        "/features": {"key": "id", "counter": "/counters/feat"},
        "/release_windows": {"key": "id", "counter": "/counters/win"},
        "/compositions": {"key": "id", "counter": "/counters/cpl"},
        "/dcp_packages": {"key": "id", "counter": "/counters/dcp"},
        "/certificates": {"key": "id", "counter": "/counters/cert"},
        "/bookings": {"key": "id", "counter": "/counters/bkg"},
        "/kdms": {"key": "id", "counter": "/counters/kdm"},
        "/shipments": {"key": "id", "counter": "/counters/shp"},
        "/box_office_reports": {"key": "id", "counter": "/counters/bor"},
        "/events": {"key": "event_id", "counter": "/counters/evt"},
        "/sites": {"key": "id"},
        "/screens": {"key": "id"},
    },
}

_ROW_COLLECTIONS = (
    "features", "release_windows", "compositions", "dcp_packages", "certificates",
    "bookings", "kdms", "shipments", "box_office_reports",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a proposed seed/advance edit against the desk's domain invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}")
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("state snapshots must be dictionaries")

    before_events = before.get("events", {}) or {}
    after_events = after.get("events", {}) or {}
    for event_id, row in before_events.items():
        if event_id not in after_events:
            raise ValueError(f"the distribution event ledger is append-only: {event_id} was removed")
        if after_events[event_id] != row:
            raise ValueError(f"committed ledger event {event_id} cannot be rewritten")

    if mode == "advance":
        if before.get("profile") != after.get("profile"):
            raise ValueError("the distributor profile is immutable in advance mode")
        for pointer in _ROW_COLLECTIONS:
            before_rows = before.get(pointer, {}) or {}
            after_rows = after.get(pointer, {}) or {}
            for row_id, row in before_rows.items():
                if row_id not in after_rows:
                    raise ValueError(f"{pointer}/{row_id} is committed history and cannot be deleted")
                if after_rows[row_id] != row:
                    raise ValueError(f"{pointer}/{row_id} is committed history and cannot be edited")

    features = after.get("features", {}) or {}
    windows = after.get("release_windows", {}) or {}
    compositions = after.get("compositions", {}) or {}
    packages = after.get("dcp_packages", {}) or {}
    sites = after.get("sites", {}) or {}
    screens = after.get("screens", {}) or {}
    certificates = after.get("certificates", {}) or {}
    bookings = after.get("bookings", {}) or {}

    for window_id, window in windows.items():
        if window.get("feature_id") not in features:
            raise ValueError(f"release window {window_id} references unknown feature {window.get('feature_id')}")
    for comp_id in sorted(compositions):
        comp = compositions[comp_id]
        if comp.get("feature_id") not in features:
            raise ValueError(f"composition {comp_id} references unknown feature {comp.get('feature_id')}")
        ov_id = comp.get("referenced_ov_id")
        if comp.get("package_type") == "VF":
            if ov_id not in compositions:
                raise ValueError(f"VF composition {comp_id} must reference an existing OV")
            ov = compositions[ov_id]
            if ov.get("feature_id") != comp.get("feature_id") or ov.get("version_number") != comp.get("version_number"):
                raise ValueError(f"VF composition {comp_id} must share feature and version number with its OV")
        if not comp.get("content_title_text"):
            raise ValueError(f"composition {comp_id} has no ContentTitleText")
    for cert_id, cert in certificates.items():
        if cert.get("screen_id") not in screens:
            raise ValueError(f"certificate {cert_id} references unknown screen {cert.get('screen_id')}")
        if cert.get("dn_qualifier") != cert.get("thumbprint"):
            raise ValueError(f"certificate {cert_id} dnQualifier must equal the public-key thumbprint")
    for package_id in sorted(packages):
        package = packages[package_id]
        members = package.get("composition_ids") or []
        if not members:
            raise ValueError(f"package {package_id} has no compositions")
        if package.get("primary_composition_id") not in members:
            raise ValueError(f"package {package_id} primary composition is not a member")
        owner = None
        for comp_id in members:
            comp = compositions.get(comp_id)
            if comp is None:
                raise ValueError(f"package {package_id} references unknown composition {comp_id}")
            if owner is None:
                owner = comp.get("feature_id")
            elif comp.get("feature_id") != owner:
                raise ValueError(f"package {package_id} mixes compositions from several features")
        primary = compositions.get(package.get("primary_composition_id"))
        if primary is not None and package.get("dcp_name") != primary.get("content_title_text"):
            raise ValueError(f"package {package_id} dcp_name must equal the primary composition's ContentTitleText")
    for booking_id, booking in bookings.items():
        if booking.get("site_id") not in sites:
            raise ValueError(f"booking {booking_id} references unknown site {booking.get('site_id')}")
        screen = screens.get(booking.get("screen_id"))
        if screen is None:
            raise ValueError(f"booking {booking_id} references unknown screen {booking.get('screen_id')}")
        if screen.get("site_id") != booking.get("site_id"):
            raise ValueError(f"booking {booking_id} screen does not belong to its site")
        if booking.get("release_window_id") not in windows:
            raise ValueError(f"booking {booking_id} references unknown release window")
        if booking.get("feature_id") not in features:
            raise ValueError(f"booking {booking_id} references unknown feature")
        if booking.get("composition_id") not in compositions:
            raise ValueError(f"booking {booking_id} references unknown composition")


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class TheatricalReleaseDistributionDesk:
    """Theatrical distribution, DCP/KDM key-delivery and box-office settlement desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TheatricalReleaseDistributionDeskState(**config)

    # ------------------------------------------------------------------ internal helpers
    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> date:
        return _as_date(self.config.profile.today) or date(2026, 10, 5)

    def _today_dt(self) -> datetime:
        day = self._today()
        return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)

    def _policy(self, key: str) -> float:
        return float(self.config.profile.policy_windows.get(key, 0))

    def _next_id(self, kind: str, prefix: str) -> str:
        number = int(self.config.counters.get(kind, 1))
        self.config.counters[kind] = number + 1
        return f"{prefix}{number}"

    def _refuse(self, code: int, status: str, message: str, domain: str, reason: str, detail: str) -> dict:
        return {
            "error": {
                "code": code,
                "status": status,
                "message": message,
                "errors": [{"domain": domain, "reason": reason, "message": detail}],
            }
        }

    def _record_event(self, event_type: str, payload_ref: str, feature_id: Optional[str] = None,
                      window_id: Optional[str] = None, booking_id: Optional[str] = None) -> None:
        event_id = self._next_id("evt", "evt_")
        self.config.events[event_id] = DistributionEvent(
            event_id=event_id, feature_id=feature_id, window_id=window_id, booking_id=booking_id,
            type=event_type, created_at=self._now(), payload_ref=payload_ref,
        )

    def _tz_offset(self, site_id: str) -> float:
        site = self.config.sites.get(site_id)
        if site is None:
            return 0.0
        return float(_TIMEZONE_UTC_OFFSETS.get(site.timezone, 0.0))

    def _certificates_for_screen(self, screen: Screen) -> List[ServerCertificate]:
        certs = [c for c in self.config.certificates.values() if c.screen_id == screen.id]
        return sorted(certs, key=lambda c: (c.registered_at, c.id))

    def _active_certificate(self, screen: Optional[Screen]) -> Optional[ServerCertificate]:
        if screen is None:
            return None
        today_dt = self._today_dt()
        best: Optional[ServerCertificate] = None
        for cert in self._certificates_for_screen(screen):
            not_after = _as_dt(cert.not_after)
            not_before = _as_dt(cert.not_before)
            if not_after is None or not_after < today_dt:
                continue
            if not_before is not None and not_before > today_dt:
                continue
            if best is None or (cert.registered_at or "") > (best.registered_at or ""):
                best = cert
        return best

    def _refresh_screen_certificate(self, screen: Screen) -> None:
        screen.certificate_ids = sorted(c.id for c in self.config.certificates.values() if c.screen_id == screen.id)
        screen.has_active_certificate = self._active_certificate(screen) is not None

    def _sound_capable(self, screen: Screen, composition: Composition) -> bool:
        if composition.resolution == "4K" and screen.resolution_capability != "4K":
            return False
        return composition.audio_config in screen.supported_audio_configs

    def _required_capabilities(self, screen: Screen, composition: Composition) -> List[dict]:
        problems = []
        if composition.resolution == "4K" and screen.resolution_capability != "4K":
            problems.append({
                "domain": "booking", "reason": "formatUnsupported",
                "message": f"Screen {screen.id} is {screen.resolution_capability} but {composition.id} is 4K.",
            })
        if composition.audio_config not in screen.supported_audio_configs:
            problems.append({
                "domain": "booking", "reason": "formatUnsupported",
                "message": f"Screen {screen.id} does not support audio_config {composition.audio_config} carried by {composition.id}.",
            })
        return problems

    def _window_requirement(self, booking: Booking) -> Dict[str, datetime]:
        offset = self._tz_offset(booking.site_id)
        start = _as_dt(booking.playdate_start) or self._today_dt()
        end = _as_dt(booking.playdate_end) or start
        return {
            "earliest_before": start - timedelta(hours=offset),
            "latest_after": end + timedelta(days=1) - timedelta(hours=offset),
        }

    def _window_covers(self, booking: Booking, not_before: str, not_after: str) -> bool:
        requirement = self._window_requirement(booking)
        start = _as_dt(not_before)
        end = _as_dt(not_after)
        if start is None or end is None:
            return False
        return start <= requirement["earliest_before"] and end >= requirement["latest_after"]

    def _kdm_covers_booking(self, kdm: Kdm, booking: Booking) -> bool:
        if kdm.state == "revoked" or kdm.kdm_type != "exhibition":
            return False
        if kdm.booking_id != booking.id:
            return False
        return self._window_covers(booking, kdm.not_valid_before, kdm.not_valid_after)

    def _shipments_for_booking(self, booking_id: str) -> List[Shipment]:
        rows = [s for s in self.config.shipments.values() if booking_id in s.booking_ids]
        return sorted(rows, key=lambda s: s.id)

    def _reports_for_booking(self, booking_id: str) -> List[BoxOfficeReport]:
        rows = [r for r in self.config.box_office_reports.values() if r.booking_id == booking_id]
        return sorted(rows, key=lambda r: r.week_ending)

    def _report_for_week(self, booking_id: str, week_ending: str) -> Optional[BoxOfficeReport]:
        for report in self.config.box_office_reports.values():
            if report.booking_id == booking_id and report.week_ending == week_ending:
                return report
        return None

    def _week_number(self, booking: Booking, sunday: date) -> int:
        start = _as_date(booking.playdate_start) or sunday
        return (sunday - start).days // 7 + 1

    def _week_share_pct(self, booking: Booking, week_number: int) -> float:
        ladder = list(booking.weekly_share_pct or [])
        if ladder:
            index = min(max(week_number, 1), 10) - 1
            if index >= len(ladder):
                index = len(ladder) - 1
            return float(ladder[index])
        if booking.distributor_share_pct is not None:
            return float(booking.distributor_share_pct)
        feature = self.config.features.get(booking.feature_id)
        if feature is not None:
            return float(feature.distributor_share_default_pct)
        return 0.0

    def _week_rental(self, booking: Booking, week_number: int, admissions: int, gross: float) -> float:
        method = booking.film_hire_method
        screen = self.config.screens.get(booking.screen_id)
        pct = self._week_share_pct(booking, week_number)
        house_cost = 0.0
        if booking.deduct_house_costs and screen is not None:
            average = (gross / admissions) if admissions else 0.0
            house_cost = float(screen.house_seats) * average
        net = max(gross - house_cost, 0.0)
        fixed = float(booking.distributor_minimum_amount or 0.0)
        sessions = float(booking.shows_per_day) * 7.0

        if method == "distributor_fixed_amount_per_session":
            return round(fixed * sessions, 2)
        if method == "distributor_fixed_amount_per_week":
            return round(fixed, 2)
        if method == "distributor_fixed_amount_contract":
            return 0.0
        if method == "exhibitor_fixed_amount_per_session":
            return round(max(gross - fixed * sessions, 0.0), 2)
        if method == "exhibitor_fixed_amount_per_week":
            return round(max(gross - fixed, 0.0), 2)
        if method in ("minimum_average_net_ticket_price_per_capita", "minimum_average_guarantee_per_capita",
                      "minimum_guarantee_per_capita", "minimum_guarantee_dual_level"):
            price = float(booking.min_ticket_price or 0.0)
            return round(max(net * pct / 100.0, admissions * price), 2)
        if method == "tiered_based_on_contract_revenue":
            tier = max(pct - 5.0 * (week_number - 1), 0.0)
            return round(net * tier / 100.0, 2)
        if method == "minimum_guarantee_by_week":
            return round(max(net * pct / 100.0, fixed), 2)
        return round(net * pct / 100.0, 2)

    # ------------------------------------------------------------------ deadline engine
    def _deadline_row(self, *, entity_ref: str, category: str, obligation: str, basis_field: str,
                      basis_at: str, due_at: str, consequence: str, source: str,
                      feature_id: Optional[str] = None, window_id: Optional[str] = None,
                      booking_id: Optional[str] = None, met: bool = False,
                      expired: bool = False) -> dict:
        due_dt = _as_dt(due_at) or _as_dt(basis_at) or self._today_dt()
        hours = (due_dt - self._today_dt()).total_seconds() / 3600.0
        if met:
            status = "met"
        elif expired:
            status = "expired"
        elif hours < 0:
            status = "overdue"
        elif hours <= 48:
            status = "due_soon"
        else:
            status = "upcoming"
        return {
            "deadline_id": "DDL-%05d" % _stable_number(f"{entity_ref}|{category}|{basis_at}"),
            "entity_ref": entity_ref,
            "feature_id": feature_id,
            "window_id": window_id,
            "booking_id": booking_id,
            "category": category,
            "obligation": obligation,
            "basis_field": basis_field,
            "basis_at": basis_at,
            "due_at": _fmt_dt(due_dt),
            "hours_remaining": round(hours, 2),
            "status": status,
            "consequence": consequence,
            "source": source,
        }

    def _iter_deadlines(self) -> List[dict]:
        rows: List[dict] = []
        today_dt = self._today_dt()

        for cert_id in sorted(self.config.certificates):
            cert = self.config.certificates[cert_id]
            not_after = _as_dt(cert.not_after) or today_dt
            rows.append(self._deadline_row(
                entity_ref=cert.id, category="certificate_expiry",
                obligation=f"Renew the media-block certificate for screen {cert.screen_id}",
                basis_field="certificate.not_after", basis_at=cert.not_after,
                due_at=_fmt_dt(not_after),
                consequence="A KDM cannot be issued after the certificate expires.",
                source=SRC_KDM, expired=not_after < today_dt,
            ))

        for window_id in sorted(self.config.release_windows):
            window = self.config.release_windows[window_id]
            if window.status == "planned":
                rows.append(self._deadline_row(
                    entity_ref=window.id, category="window_open",
                    obligation=f"Open the {window.name} release window in {window.territory}",
                    basis_field="release_window.window_start", basis_at=window.window_start,
                    due_at=window.window_start + "T00:00:00Z",
                    consequence="Screens cannot be booked before the window opens.",
                    source=SRC_ISDCF, feature_id=window.feature_id, window_id=window.id,
                    met=window.window_start <= self.config.profile.today,
                ))

        for kdm_id in sorted(self.config.kdms):
            kdm = self.config.kdms[kdm_id]
            if kdm.state == "revoked":
                continue
            not_after = _as_dt(kdm.not_valid_after) or today_dt
            due = not_after - timedelta(hours=self._policy("kdm_window_grace_hours"))
            booking = self.config.bookings.get(kdm.booking_id)
            rows.append(self._deadline_row(
                entity_ref=kdm.id, category="kdm_window_expiry",
                obligation=f"Re-issue keys if the run is held over past {_fmt_date(not_after.date())}",
                basis_field="kdm.not_valid_after", basis_at=kdm.not_valid_after, due_at=_fmt_dt(due),
                consequence=("After the window closes the media block will refuse to start a new show; "
                             "a show already in progress may continue at most 6 hours."),
                source=SRC_KDM_CERTS,
                feature_id=booking.feature_id if booking else None,
                window_id=booking.release_window_id if booking else None,
                booking_id=kdm.booking_id, expired=not_after < today_dt,
            ))

        for booking_id in sorted(self.config.bookings):
            booking = self.config.bookings[booking_id]
            start_dt = _as_dt(booking.playdate_start) or today_dt
            end_dt = _as_dt(booking.playdate_end) or start_dt

            if booking.status in ("submitted", "confirmed", "played"):
                due = start_dt - timedelta(days=self._policy("booking_confirmation_lead_days"))
                rows.append(self._deadline_row(
                    entity_ref=booking.id, category="booking_confirmation",
                    obligation="Obtain exhibitor confirmation",
                    basis_field="booking.submitted_at", basis_at=booking.submitted_at or self._now(),
                    due_at=_fmt_dt(due),
                    consequence="Unconfirmed screens cannot be issued keys and are not covered by the window.",
                    source=SRC_VISTA, feature_id=booking.feature_id,
                    window_id=booking.release_window_id, booking_id=booking.id,
                    met=booking.status != "submitted",
                ))

            if booking.status in ("confirmed", "played"):
                shipments = self._shipments_for_booking(booking.id)
                delivered = any(s.state in ("received", "ingested") for s in shipments)
                ingested = any(s.ingested_verified for s in shipments)
                shipment = shipments[0] if shipments else None

                rows.append(self._deadline_row(
                    entity_ref=booking.id, category="dcp_delivery",
                    obligation="Deliver the DCP package to the site",
                    basis_field="booking.playdate_start", basis_at=booking.playdate_start,
                    due_at=_fmt_dt(start_dt - timedelta(days=self._policy("dcp_delivery_lead_days"))),
                    consequence="A package that arrives late cannot be ingested before the first playdate.",
                    source=SRC_INGEST, feature_id=booking.feature_id,
                    window_id=booking.release_window_id, booking_id=booking.id, met=delivered,
                ))
                rows.append(self._deadline_row(
                    entity_ref=booking.id, category="dcp_ingest",
                    obligation="Confirm the DCP is ingested into the media block",
                    basis_field="shipment.expected_arrival" if shipment else "booking.playdate_start",
                    basis_at=shipment.expected_arrival if shipment else booking.playdate_start,
                    due_at=_fmt_dt(start_dt - timedelta(days=self._policy("dcp_ingest_lead_days"))),
                    consequence="An un-ingested package cannot be played even when its key is present.",
                    source=SRC_INGEST, feature_id=booking.feature_id,
                    window_id=booking.release_window_id, booking_id=booking.id, met=ingested,
                ))

                covered = any(
                    self._kdm_covers_booking(kdm, booking)
                    for kdm in self.config.kdms.values() if kdm.booking_id == booking.id
                )
                rows.append(self._deadline_row(
                    entity_ref=booking.id, category="kdm_issue",
                    obligation="Issue exhibition KDMs covering the playdates",
                    basis_field="booking.playdate_start", basis_at=booking.playdate_start,
                    due_at=_fmt_dt(start_dt - timedelta(days=self._policy("kdm_issue_lead_days"))),
                    consequence="Without a covering KDM the media block refuses to start the show.",
                    source=SRC_KDM_CERTS, feature_id=booking.feature_id,
                    window_id=booking.release_window_id, booking_id=booking.id, met=covered,
                ))

                window = self.config.release_windows.get(booking.release_window_id)
                if booking.status == "confirmed" and window is not None and window.holdover_allowed:
                    rows.append(self._deadline_row(
                        entity_ref=booking.id, category="holdover_decision",
                        obligation=f"Decide the holdover for the run ending {booking.playdate_end}",
                        basis_field="booking.playdate_end", basis_at=booking.playdate_end,
                        due_at=_fmt_dt(end_dt - timedelta(days=self._policy("holdover_decision_days_before_end"))),
                        consequence="A holdover must be granted before the run ends and requires new or extended KDMs.",
                        source=SRC_ONACCOUNT, feature_id=booking.feature_id,
                        window_id=booking.release_window_id, booking_id=booking.id,
                    ))

                rows.append(self._deadline_row(
                    entity_ref=booking.id, category="film_rental_settlement",
                    obligation="Settle the film-rental balance for the run",
                    basis_field="booking.playdate_end", basis_at=booking.playdate_end,
                    due_at=_fmt_dt(end_dt + timedelta(days=self._policy("film_rental_settlement_days_after_run"))),
                    consequence="Payment is due within 30 days of screening.",
                    source=SRC_SETTLEMENT, feature_id=booking.feature_id,
                    window_id=booking.release_window_id, booking_id=booking.id,
                ))

                report_days = self._policy("box_office_report_days_after_week_end")
                for sunday in _sundays_between(_as_date(booking.playdate_start), _as_date(booking.playdate_end)):
                    if self._report_for_week(booking.id, sunday.isoformat()) is None:
                        due = datetime(sunday.year, sunday.month, sunday.day, tzinfo=timezone.utc) + timedelta(days=report_days)
                        rows.append(self._deadline_row(
                            entity_ref=booking.id, category="box_office_report",
                            obligation=f"Receive the box-office statement for the week ending {sunday.isoformat()}",
                            basis_field="booking.playdate_start", basis_at=sunday.isoformat(),
                            due_at=_fmt_dt(due),
                            consequence="Film rental cannot be settled without the exhibitor's weekly statement.",
                            source=SRC_BOXOFFICE, feature_id=booking.feature_id,
                            window_id=booking.release_window_id, booking_id=booking.id,
                        ))

                for report in self._reports_for_booking(booking.id):
                    sunday = _as_date(report.week_ending)
                    if sunday is None:
                        continue
                    week_number = self._week_number(booking, sunday)
                    week_start = start_dt + timedelta(days=7 * (week_number - 1))
                    due = week_start + timedelta(days=self._policy("on_account_payment_days_after_week_start"))
                    rows.append(self._deadline_row(
                        entity_ref=report.id, category="on_account_payment",
                        obligation=f"Pay the exhibitor on-account estimate for the week beginning {_fmt_date(week_start.date())}",
                        basis_field="booking.playdate_start", basis_at=_fmt_date(week_start.date()),
                        due_at=_fmt_dt(due),
                        consequence="On-account estimates are typically paid about 21 days after a playdate week begins.",
                        source=SRC_ONACCOUNT, feature_id=booking.feature_id,
                        window_id=booking.release_window_id, booking_id=booking.id,
                    ))

        rows.sort(key=lambda row: (row["due_at"], row["deadline_id"]))
        return rows

    def _next_due(self, rows: List[dict]) -> Optional[dict]:
        pending = [row for row in rows if row["status"] not in ("met", "waived")]
        if not pending:
            return None
        row = pending[0]
        return {
            "deadline_id": row["deadline_id"],
            "category": row["category"],
            "due_at": row["due_at"],
            "status": row["status"],
        }

    def _confirmation_deadlines(self, booking: Booking, met: bool = False) -> List[dict]:
        start_dt = _as_dt(booking.playdate_start) or self._today_dt()
        due = start_dt - timedelta(days=self._policy("booking_confirmation_lead_days"))
        return [self._deadline_row(
            entity_ref=booking.id, category="booking_confirmation",
            obligation="Obtain exhibitor confirmation",
            basis_field="booking.submitted_at", basis_at=booking.submitted_at or self._now(),
            due_at=_fmt_dt(due),
            consequence="Unconfirmed screens cannot be issued keys and are not covered by the window.",
            source=SRC_VISTA, feature_id=booking.feature_id,
            window_id=booking.release_window_id, booking_id=booking.id,
            met=met,
        )]

    # ------------------------------------------------------------------ profile / reference
    @tool
    def get_distributor_profile(self) -> dict:
        """Read the distributor's registry identity, ISDCF codes, KDM signer and policy windows.

        Returns:
            Dictionary with the DistributorProfile, including policy_windows and today.
        """
        return self.config.profile.model_dump()

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None, limit: int = 50) -> dict:
        """Read a closed reference vocabulary the other tools validate against.

        Args:
            table: Reference table name; null returns the table index.
            query: Case-insensitive substring filter over the table rows.
            limit: Maximum rows returned.

        Returns:
            Dictionary with the table name, total_results and items, or the table index.
        """
        if table is None:
            names = sorted(_REFERENCE_TABLES)
            return {
                "table": None,
                "total_results": len(names),
                "tables": names,
                "items": [{"table": name, "row_count": len(_REFERENCE_TABLES[name])} for name in names],
            }
        if table not in _REFERENCE_TABLES:
            return self._refuse(400, "INVALID_ARGUMENT", "Unknown reference table.", "reference",
                                "invalidValue", f"table '{table}' is not a known reference table.")
        rows = list(_REFERENCE_TABLES[table])
        if query:
            needle = query.lower()
            rows = [row for row in rows if needle in str(row).lower()]
        capped = rows[: max(int(limit), 0)]
        return {"table": table, "total_results": len(rows), "items": capped}

    # ------------------------------------------------------------------ features
    @tool
    def list_features(self, state: Optional[str] = None, query: Optional[str] = None, limit: int = 50) -> dict:
        """List the titles on the slate with their workload summary.

        Args:
            state: Filter by Feature.state (registered, in_release, closed).
            query: Substring filter over the feature title.
            limit: Maximum features returned.

        Returns:
            Dictionary with total_results and feature summaries.
        """
        deadlines = self._iter_deadlines()
        rows = []
        for feature_id in sorted(self.config.features):
            feature = self.config.features[feature_id]
            if state is not None and feature.state != state:
                continue
            if query and query.lower() not in feature.title.lower():
                continue
            window_ids = [w.id for w in self.config.release_windows.values() if w.feature_id == feature.id]
            open_bookings = [
                b for b in self.config.bookings.values()
                if b.feature_id == feature.id and b.status in ("submitted", "confirmed", "played")
            ]
            scoped = [row for row in deadlines if row["feature_id"] == feature.id]
            rows.append({
                "id": feature.id,
                "title": feature.title,
                "eidr_id": feature.eidr_id,
                "content_kind": feature.content_kind,
                "runtime_minutes": feature.runtime_minutes,
                "state": feature.state,
                "window_count": len(window_ids),
                "open_booking_count": len(open_bookings),
                "next_due": self._next_due(scoped),
            })
        return {"total_results": len(rows), "features": rows[: max(int(limit), 0)]}

    @tool
    def get_feature(self, feature_id: Optional[str] = None) -> dict:
        """Read one title with its windows, compositions and package summaries folded in.

        Args:
            feature_id: Feature id from register_feature or list_features.

        Returns:
            Dictionary with the Feature plus release_windows, compositions and packages.
        """
        feature = self.config.features.get(feature_id or "")
        if feature is None:
            return self._refuse(404, "NOT_FOUND", "Feature not found.", "feature", "notFound",
                                f"No feature with id {feature_id}.")
        payload = feature.model_dump()
        payload["release_windows"] = [
            self.config.release_windows[wid].model_dump()
            for wid in sorted(self.config.release_windows)
            if self.config.release_windows[wid].feature_id == feature.id
        ]
        compositions = [
            self.config.compositions[cid] for cid in sorted(self.config.compositions)
            if self.config.compositions[cid].feature_id == feature.id
        ]
        payload["compositions"] = [{
            "id": c.id,
            "cpl_uuid": c.cpl_uuid,
            "content_title_text": c.content_title_text,
            "package_type": c.package_type,
            "referenced_ov_id": c.referenced_ov_id,
            "encrypted": c.encrypted,
            "resolution": c.resolution,
            "audio_config": c.audio_config,
            "state": c.state,
        } for c in compositions]
        composition_ids = {c.id for c in compositions}
        payload["packages"] = [{
            "id": p.id,
            "dcp_name": p.dcp_name,
            "size_bytes": p.size_bytes,
            "state": p.state,
            "composition_ids": list(p.composition_ids),
        } for p in sorted(self.config.dcp_packages.values(), key=lambda p: p.id)
            if composition_ids.intersection(p.composition_ids)]
        return payload

    @tool
    def register_feature(self, title: Optional[str] = None, eidr_id: Optional[str] = None,
                         content_kind: Optional[str] = None, runtime_minutes: Optional[int] = None,
                         original_language: Optional[str] = None, native_aspect_ratio: Optional[str] = None,
                         distributor_share_default_pct: Optional[float] = None) -> dict:
        """Onboard a title with its registry identity and structural facts.

        Args:
            title: Working title, 1-120 characters.
            eidr_id: Unique EIDR content DOI, e.g. 10.5240/34FF-5D79-E92A-86DB-0B99-K.
            content_kind: ISDCF content type code (FTR, TLR, SHR, ...).
            runtime_minutes: Runtime in minutes, greater than 0.
            original_language: ISDCF language code, uppercase.
            native_aspect_ratio: Native aspect ratio such as 1.85, 2.39 or 2.00.
            distributor_share_default_pct: Default film-hire percentage, 0-100.

        Returns:
            Dictionary with the created Feature, or a refusal.
        """
        if not title or not title.strip() or len(title) > 120:
            return self._refuse(400, "INVALID_ARGUMENT", "A title of 1-120 characters is required.",
                                "feature", "invalidValue", "title must be 1-120 characters.")
        if not eidr_id or not _EIDR_RE.match(eidr_id):
            return self._refuse(400, "INVALID_ARGUMENT", "The EIDR content id is malformed.", "feature",
                                "eidrIdMalformed", f"eidr_id {eidr_id} is not a 10.5240 DOI.")
        for existing in self.config.features.values():
            if existing.eidr_id == eidr_id:
                return self._refuse(409, "FAILED_PRECONDITION", "That EIDR content id is already registered.",
                                    "feature", "eidrIdAlreadyRegistered",
                                    f"eidr_id {eidr_id} belongs to {existing.id}.")
        if content_kind not in CONTENT_KIND_CODES:
            return self._refuse(400, "INVALID_ARGUMENT", "Unknown ISDCF content kind.", "feature",
                                "invalidContentKind", f"content_kind '{content_kind}' is not registered.")
        if runtime_minutes is None or int(runtime_minutes) <= 0:
            return self._refuse(400, "INVALID_ARGUMENT", "Runtime must be a positive number of minutes.",
                                "feature", "invalidValue", "runtime_minutes must be greater than 0.")
        if distributor_share_default_pct is None or not (0 <= float(distributor_share_default_pct) <= 100):
            return self._refuse(400, "INVALID_ARGUMENT", "The default distributor share must be 0-100.",
                                "feature", "invalidValue", "distributor_share_default_pct must be between 0 and 100.")

        feature_id = self._next_id("feat", "feat_")
        feature = Feature(
            id=feature_id, title=title.strip(), eidr_id=eidr_id, content_kind=content_kind,
            runtime_minutes=int(runtime_minutes),
            original_language=(original_language or "EN").strip().upper(),
            native_aspect_ratio=str(native_aspect_ratio or "2.39"),
            distributor_share_default_pct=float(distributor_share_default_pct),
            state="registered", release_window_ids=[],
        )
        self.config.features[feature_id] = feature
        self._record_event("feature.registered", feature_id, feature_id=feature_id)
        return feature.model_dump()

    # ------------------------------------------------------------------ release windows
    @tool
    def create_release_window(self, feature_id: Optional[str] = None, name: Optional[str] = None,
                              territory: Optional[str] = None, release_type: str = "wide",
                              window_start: Optional[str] = None, window_end: Optional[str] = None,
                              minimum_screens: int = 0, holdover_allowed: bool = True) -> dict:
        """Open the dated theatrical run a title is booked into.

        Args:
            feature_id: Owning Feature id.
            name: Window label, e.g. Domestic wide.
            territory: Playing territory from territory_rating_codes; INT allowed.
            release_type: wide, limited, exclusive or event.
            window_start: ISO date of the first playdate day.
            window_end: ISO date of the last contracted playdate day.
            minimum_screens: Screen obligation checked at booked status.
            holdover_allowed: Whether bookings in the window may be extended.

        Returns:
            Dictionary with the created ReleaseWindow, or a refusal.
        """
        feature = self.config.features.get(feature_id or "")
        if feature is None:
            return self._refuse(404, "NOT_FOUND", "Feature not found.", "feature", "notFound",
                                f"No feature with id {feature_id}.")
        start = _as_date(window_start)
        end = _as_date(window_end)
        if start is None or end is None:
            return self._refuse(400, "INVALID_ARGUMENT", "Window dates must be ISO dates.", "window",
                                "invalidValue", "window_start and window_end must be ISO-8601 dates.")
        if end < start:
            return self._refuse(409, "FAILED_PRECONDITION", "The window ends before it starts.", "window",
                                "windowEndBeforeStart", f"window_end {window_end} precedes window_start {window_start}.")
        if release_type not in ("wide", "limited", "exclusive", "event"):
            return self._refuse(400, "INVALID_ARGUMENT", "Unknown release type.", "window",
                                "invalidValue", f"release_type '{release_type}' is not wide/limited/exclusive/event.")
        if not _valid_territory(territory or ""):
            return self._refuse(400, "INVALID_ARGUMENT", "Unknown territory code.", "window",
                                "invalidValue", f"territory '{territory}' is not a territory_rating_codes value.")
        if minimum_screens is None or int(minimum_screens) < 0:
            return self._refuse(400, "INVALID_ARGUMENT", "minimum_screens must be at least 0.", "window",
                                "invalidValue", "minimum_screens must be >= 0.")
        for existing in self.config.release_windows.values():
            if existing.feature_id != feature.id or existing.territory != territory:
                continue
            other_start = _as_date(existing.window_start)
            other_end = _as_date(existing.window_end)
            if other_start is None or other_end is None:
                continue
            if start <= other_end and other_start <= end:
                return self._refuse(409, "FAILED_PRECONDITION",
                                    "The window overlaps an existing window for this feature and territory.",
                                    "window", "windowOverlap",
                                    f"{window_start}..{window_end} overlaps {existing.id}.")

        window_id = self._next_id("win", "win_")
        window = ReleaseWindow(
            id=window_id, feature_id=feature.id, name=(name or "Release").strip(), territory=territory,
            release_type=release_type, window_start=start.isoformat(), window_end=end.isoformat(),
            minimum_screens=int(minimum_screens), holdover_allowed=bool(holdover_allowed), status="planned",
        )
        self.config.release_windows[window_id] = window
        feature.release_window_ids.append(window_id)
        if start <= self._today():
            feature.state = "in_release"
        self._record_event("window.opened", window_id, feature_id=feature.id, window_id=window_id)
        return window.model_dump()

    @tool
    def get_release_window(self, window_id: Optional[str] = None) -> dict:
        """Read one run with its bookings and per-screen key and package coverage.

        Args:
            window_id: Window id from create_release_window or get_feature.

        Returns:
            Dictionary with the ReleaseWindow plus bookings and coverage.
        """
        window = self.config.release_windows.get(window_id or "")
        if window is None:
            return self._refuse(404, "NOT_FOUND", "Release window not found.", "window", "notFound",
                                f"No window with id {window_id}.")
        bookings = [
            self.config.bookings[bid] for bid in sorted(self.config.bookings)
            if self.config.bookings[bid].release_window_id == window.id
        ]
        payload = window.model_dump()
        payload["bookings"] = [{
            "id": booking.id,
            "site_id": booking.site_id,
            "screen_id": booking.screen_id,
            "feature_id": booking.feature_id,
            "composition_id": booking.composition_id,
            "playdate_start": booking.playdate_start,
            "playdate_end": booking.playdate_end,
            "status": booking.status,
        } for booking in bookings]
        confirmed = [b for b in bookings if b.status in ("confirmed", "played")]
        with_kdm = set()
        with_ingest = set()
        for booking in confirmed:
            if any(self._kdm_covers_booking(kdm, booking) for kdm in self.config.kdms.values()):
                with_kdm.add(booking.screen_id)
            if any(s.ingested_verified for s in self._shipments_for_booking(booking.id)):
                with_ingest.add(booking.screen_id)
        payload["coverage"] = {
            "confirmed_screens": len({b.screen_id for b in confirmed}),
            "screens_with_covering_kdm": len(with_kdm),
            "screens_with_ingested_dcp": len(with_ingest),
        }
        return payload

    # ------------------------------------------------------------------ naming
    @tool
    def validate_dcpc_name(self, content_title_text: Optional[str] = None,
                           compare_content_title_text: Optional[str] = None) -> dict:
        """Parse a candidate ISDCF DCP name and report per-field verdicts.

        Args:
            content_title_text: The DCNC name to parse.
            compare_content_title_text: Optional second DCNC name to check as an OV/VF pair.

        Returns:
            Dictionary with parsed fields, fields_valid, violations and the ov_vf_link verdict.
        """
        result = _parse_dcpc(content_title_text or "")
        ov_vf_link = None
        if compare_content_title_text:
            other = _parse_dcpc(compare_content_title_text)
            first = result["parsed"]
            second = other["parsed"]
            shared = {}
            differences = []
            for key in ("title", "content_type_base", "version_number", "aspect_ratio", "language"):
                if first.get(key) is not None and first.get(key) == second.get(key):
                    shared[key] = first.get(key)
                else:
                    differences.append(key)
            ov_vf_link = {
                "first": content_title_text,
                "second": compare_content_title_text,
                "linked": len(differences) == 0,
                "shared_fields": shared,
                "differences": differences,
                "message": ("An OV and its VF share title, version number and correlated fields."
                            if not differences else
                            "The two names do not share title, version number and correlated fields."),
            }
        return {
            "content_title_text": content_title_text,
            "parsed": result["parsed"],
            "fields_valid": result["fields_valid"],
            "field_count": result["field_count"],
            "violations": result["violations"],
            "ov_vf_link": ov_vf_link,
        }

    # ------------------------------------------------------------------ compositions
    @tool
    def create_composition(self, feature_id: Optional[str] = None, content_title_text: Optional[str] = None,
                           package_type: Optional[str] = None, referenced_ov_id: Optional[str] = None,
                           language: Optional[str] = None, territory_rating: Optional[str] = None,
                           audio_config: str = "51", resolution: str = "2K", standard: str = "SMPTE",
                           encrypted: bool = True, aspect_ratio: Optional[str] = None,
                           version_number: str = "1", full_content_title_text: Optional[str] = None,
                           essence_key_ids: Optional[List[str]] = None) -> dict:
        """Master a playable version of a feature (a CPL) with its DCNC name and essence keys.

        Args:
            feature_id: Owning Feature id.
            content_title_text: DCNC name placed verbatim in //CompositionPlaylist//ContentTitleText.
            package_type: OV or VF.
            referenced_ov_id: OV this VF supplements; required when package_type is VF.
            language: ISDCF language field XX-XX[+XX].
            territory_rating: DCNC field 5 value; defaults to the name's value.
            audio_config: DCNC field 6 value from audio_configs.
            resolution: 2K or 4K.
            standard: SMPTE or IOP.
            encrypted: Whether the composition is encrypted, requiring essence key ids and KDMs.
            aspect_ratio: Container and fitted ratio from aspect_ratios.
            version_number: DCNC version sub-field linking an OV to its VFs.
            full_content_title_text: Plain title; defaults to the feature title.
            essence_key_ids: UUID key identifiers; non-empty when encrypted is true.

        Returns:
            Dictionary with the created Composition, or a refusal.
        """
        feature = self.config.features.get(feature_id or "")
        if feature is None:
            return self._refuse(404, "NOT_FOUND", "Feature not found.", "feature", "notFound",
                                f"No feature with id {feature_id}.")
        if package_type not in PACKAGE_TYPES:
            return self._refuse(400, "INVALID_ARGUMENT", "package_type must be OV or VF.", "dcp",
                                "invalidDcpcName", f"package_type '{package_type}' is not OV or VF.")

        result = _parse_dcpc(content_title_text or "")
        if not result["fields_valid"]:
            first = result["violations"][0] if result["violations"] else {"message": "unknown"}
            codes = ",".join(sorted({v["code"] for v in result["violations"]}))
            return self._refuse(400, "INVALID_ARGUMENT",
                                "The content title text is not a valid ISDCF DCP name.", "dcp",
                                "invalidDcpcName",
                                f"{codes}: {first['message']}")
        parsed = result["parsed"]

        mismatches = []
        defaults = {
            "audio_config": "51",
            "resolution": "2K",
            "standard": "SMPTE",
            "version_number": "1",
        }
        given = {
            "aspect_ratio": aspect_ratio,
            "language": language,
            "territory_rating": territory_rating,
            "audio_config": audio_config,
            "resolution": resolution,
            "standard": standard,
            "version_number": version_number,
            "package_type": package_type,
        }
        for key, value in given.items():
            name_value = parsed.get(key)
            if value is None or name_value is None:
                continue
            if _norm(value) == _norm(name_value):
                continue
            if key in defaults and _norm(value) == _norm(defaults[key]):
                # the caller left this parameter at its default, so the DCP name wins
                continue
            mismatches.append(f"{key}: request '{value}' vs name '{name_value}'")
        if mismatches:
            return self._refuse(400, "INVALID_ARGUMENT",
                                "The structured fields disagree with the DCP name.", "dcp",
                                "invalidDcpcName", "; ".join(mismatches))

        composition_kind = parsed["content_type_base"]
        if composition_kind == "FTR" and feature.content_kind != "FTR":
            return self._refuse(409, "FAILED_PRECONDITION",
                                "A DCP named FTR must carry the feature content kind.", "dcp",
                                "contentKindMismatch",
                                f"{content_title_text} is FTR but {feature.id} asserts {feature.content_kind}.")
        if not feature.native_aspect_ratio:
            return self._refuse(400, "INVALID_ARGUMENT", "The feature has no native aspect ratio.", "dcp",
                                "invalidValue", f"{feature.id} has no native aspect ratio.")

        essence_keys = list(essence_key_ids or [])
        if encrypted and not essence_keys:
            return self._refuse(409, "FAILED_PRECONDITION",
                                "An encrypted composition requires essence key ids.", "dcp",
                                "missingEssenceKeyIds",
                                "essence_key_ids must be non-empty when encrypted is true.")

        resolved_version = parsed["version_number"] or str(version_number)

        if package_type == "VF":
            if not referenced_ov_id:
                return self._refuse(409, "FAILED_PRECONDITION",
                                    "A VF package must reference an existing OV of the same feature with the same version number.",
                                    "dcp", "vfWithoutOv", "referenced_ov_id is required when package_type is 'VF'.")
            ov = self.config.compositions.get(referenced_ov_id)
            if ov is None:
                return self._refuse(409, "FAILED_PRECONDITION",
                                    "A VF package must reference an existing OV of the same feature with the same version number.",
                                    "dcp", "vfWithoutOv", f"No composition with id {referenced_ov_id}.")
            if ov.package_type != "OV":
                return self._refuse(409, "FAILED_PRECONDITION", "A VF must reference an OV.", "dcp",
                                    "vfWithoutOv", f"{referenced_ov_id} is a {ov.package_type}, not an OV.")
            if ov.feature_id != feature.id or ov.version_number != resolved_version:
                return self._refuse(409, "FAILED_PRECONDITION",
                                    "A VF must share its OV's feature and version number.", "dcp",
                                    "ovVersionNumberMismatch",
                                    f"{referenced_ov_id} is {ov.feature_id} version {ov.version_number}; "
                                    f"the VF is {feature.id} version {resolved_version}.")
        else:
            referenced_ov_id = None

        composition_id = self._next_id("cpl", "cpl_")
        cpl_uuid = _stable_uuid(f"{feature.id}|{content_title_text}|{composition_id}")
        audio_language = (parsed["audio_language"] or "EN").lower()
        composition = Composition(
            id=composition_id,
            feature_id=feature.id,
            cpl_uuid=cpl_uuid,
            content_title_text=content_title_text,
            full_content_title_text=(full_content_title_text or feature.title),
            composition_metadata_asset={
                "language": audio_language,
                "content_kind": CONTENT_KIND_NAMES.get(composition_kind, "feature"),
                "version_number": resolved_version,
            },
            content_kind=composition_kind,
            version_number=resolved_version,
            aspect_ratio=parsed["aspect_ratio"],
            language=parsed["language"] or (language or "EN-XX"),
            territory_rating=parsed["territory_rating"] or (territory_rating or self.config.profile.default_territory_code),
            audio_config=parsed["audio_config"] or audio_config,
            resolution=parsed["resolution"] or resolution,
            standard=parsed["standard"] or standard,
            package_type=package_type,
            referenced_ov_id=referenced_ov_id,
            encrypted=bool(encrypted),
            essence_key_ids=essence_keys,
            state="validated",
            created_at=self._now(),
        )
        self.config.compositions[composition_id] = composition
        self._record_event("composition.registered", composition_id, feature_id=feature.id)
        payload = composition.model_dump()
        payload["cpl_xml_fragment"] = (
            '<CompositionPlaylist xmlns="http://www.smpte-ra.org/schemas/429-7/2006/CPL">'
            f"<Id>urn:uuid:{composition.cpl_uuid}</Id>"
            f"<ContentTitleText>{composition.content_title_text}</ContentTitleText>"
            "<Reel><CompositionMetadataAsset "
            'xmlns="http://www.smpte-ra.org/schemas/429-16/2014/CPL-Metadata">'
            f'<FullContentTitleText language="{audio_language}">{composition.full_content_title_text}'
            "</FullContentTitleText></CompositionMetadataAsset></Reel></CompositionPlaylist>"
        )
        return payload

    @tool
    def list_compositions(self, feature_id: Optional[str] = None, package_type: Optional[str] = None,
                          state: Optional[str] = None, limit: int = 50) -> dict:
        """List the CPLs of a feature so a composition_id can be chosen.

        Args:
            feature_id: Feature whose compositions are listed.
            package_type: Filter to OV or VF.
            state: Filter by composition state.
            limit: Maximum compositions returned.

        Returns:
            Dictionary with total_results and composition summaries, or a refusal.
        """
        feature = self.config.features.get(feature_id or "")
        if feature is None:
            return self._refuse(404, "NOT_FOUND", "Feature not found.", "feature", "notFound",
                                f"No feature with id {feature_id}.")
        rows = []
        for composition_id in sorted(self.config.compositions):
            composition = self.config.compositions[composition_id]
            if composition.feature_id != feature.id:
                continue
            if package_type is not None and composition.package_type != package_type:
                continue
            if state is not None and composition.state != state:
                continue
            rows.append({
                "id": composition.id,
                "cpl_uuid": composition.cpl_uuid,
                "content_title_text": composition.content_title_text,
                "package_type": composition.package_type,
                "referenced_ov_id": composition.referenced_ov_id,
                "version_number": composition.version_number,
                "encrypted": composition.encrypted,
                "resolution": composition.resolution,
                "audio_config": composition.audio_config,
                "territory_rating": composition.territory_rating,
                "state": composition.state,
            })
        return {"total_results": len(rows), "compositions": rows[: max(int(limit), 0)]}

    @tool
    def create_dcp_package(self, composition_ids: Optional[List[str]] = None,
                           primary_composition_id: Optional[str] = None, size_bytes: Optional[int] = None,
                           package_hash: Optional[str] = None) -> dict:
        """Assemble the shippable DCP package a Shipment references.

        Args:
            composition_ids: Non-empty list of validated or packaged CPLs to include.
            primary_composition_id: CPL whose content_title_text becomes the dcp_name.
            size_bytes: Package size in bytes, greater than 0.
            package_hash: Hex integrity digest; generated when omitted.

        Returns:
            Dictionary with the created DcpPackage, or a refusal.
        """
        members = list(composition_ids or [])
        if not members:
            return self._refuse(400, "INVALID_ARGUMENT", "A package needs at least one composition.",
                                "dcp", "compositionNotValidated", "composition_ids must be non-empty.")
        if primary_composition_id not in members:
            return self._refuse(409, "FAILED_PRECONDITION",
                                "The primary composition must be a member of composition_ids.", "dcp",
                                "primaryNotInPackage",
                                f"primary_composition_id {primary_composition_id} is not in {members}.")
        if size_bytes is None or int(size_bytes) <= 0:
            return self._refuse(400, "INVALID_ARGUMENT", "size_bytes must be greater than 0.", "dcp",
                                "invalidValue", f"size_bytes {size_bytes} is not a positive integer.")

        resolved = []
        seen = set()
        for comp_id in members:
            composition = self.config.compositions.get(comp_id)
            if composition is None:
                return self._refuse(404, "NOT_FOUND", "Composition not found.", "dcp",
                                    "compositionNotValidated", f"No composition with id {comp_id}.")
            if composition.id in seen:
                continue
            seen.add(composition.id)
            resolved.append(composition)
        for composition in resolved:
            if composition.state not in ("validated", "packaged"):
                return self._refuse(409, "FAILED_PRECONDITION",
                                    "Every composition in a package must be validated or packaged.", "dcp",
                                    "compositionNotValidated",
                                    f"{composition.id} is in state {composition.state}.")
        owners = {composition.feature_id for composition in resolved}
        if len(owners) > 1:
            detail = "; ".join(f"{c.id} belongs to {c.feature_id}" for c in resolved)
            return self._refuse(409, "FAILED_PRECONDITION",
                                "A package's compositions must all belong to one feature.", "dcp",
                                "mixedFeatures", detail)
        if all(composition.package_type == "VF" for composition in resolved):
            return self._refuse(409, "FAILED_PRECONDITION",
                                "A package cannot contain only VF supplements; it needs an OV.", "dcp",
                                "vfRequiresOv", "at least one composition must be an OV.")

        primary = self.config.compositions[primary_composition_id]
        package_id = self._next_id("dcp", "dcp_")
        digest = package_hash or _stable_hex(f"{package_id}|{primary.cpl_uuid}|{int(size_bytes)}")
        package = DcpPackage(
            id=package_id, dcp_name=primary.content_title_text,
            composition_ids=[composition.id for composition in resolved],
            primary_composition_id=primary.id, size_bytes=int(size_bytes),
            package_hash=digest, state="released", created_at=self._now(),
        )
        self.config.dcp_packages[package_id] = package
        for composition in resolved:
            if composition.state == "validated":
                composition.state = "packaged"
        self._record_event("dcp.assembled", package_id, feature_id=primary.feature_id)
        return package.model_dump()

    # ------------------------------------------------------------------ sites and screens
    @tool
    def list_sites(self, query: Optional[str] = None, territory: Optional[str] = None,
                   circuit: Optional[str] = None, limit: int = 50) -> dict:
        """List the cinemas the desk may book, with their certificate readiness.

        Args:
            query: Substring filter over site name, exhibitor or city.
            territory: Filter by site territory.
            circuit: Filter by circuit.
            limit: Maximum sites returned.

        Returns:
            Dictionary with total_results and site summaries.
        """
        deadlines = self._iter_deadlines()
        rows = []
        for site_id in sorted(self.config.sites):
            site = self.config.sites[site_id]
            if territory is not None and site.territory != territory:
                continue
            if circuit is not None and site.circuit != circuit:
                continue
            if query:
                haystack = f"{site.name} {site.exhibitor} {site.city}".lower()
                if query.lower() not in haystack:
                    continue
            screens = [self.config.screens[sid] for sid in site.screen_ids if sid in self.config.screens]
            certified = [s for s in screens if self._active_certificate(s) is not None]
            booking_ids = {
                b.id for b in self.config.bookings.values() if b.site_id == site.id
            }
            scoped = [row for row in deadlines if row["booking_id"] in booking_ids]
            rows.append({
                "id": site.id,
                "exhibitor_site_id": site.exhibitor_site_id,
                "name": site.name,
                "exhibitor": site.exhibitor,
                "circuit": site.circuit,
                "city": site.city,
                "territory": site.territory,
                "timezone": site.timezone,
                "screen_count": len(screens),
                "certified_screen_count": len(certified),
                "source": SRC_VEEZI_SITE,
                "next_due": self._next_due(scoped),
            })
        return {"total_results": len(rows), "sites": rows[: max(int(limit), 0)]}

    @tool
    def get_site(self, site_id: Optional[str] = None) -> dict:
        """Read one cinema together with its screens and each screen's certificates.

        Args:
            site_id: Site id from list_sites.

        Returns:
            Dictionary with the Site plus screens and certificates, or a refusal.
        """
        site = self.config.sites.get(site_id or "")
        if site is None:
            return self._refuse(404, "NOT_FOUND", "Site not found.", "site", "notFound",
                                f"No site with id {site_id}.")
        payload = site.model_dump()
        screens = []
        for screen_id in site.screen_ids:
            screen = self.config.screens.get(screen_id)
            if screen is None:
                continue
            certs = self._certificates_for_screen(screen)
            screens.append({
                "id": screen.id,
                "exhibitor_screen_id": screen.exhibitor_screen_id,
                "Name": screen.name,
                "ScreenNumber": screen.screen_number,
                "HasCustomLayout": screen.has_custom_layout,
                "TotalSeats": screen.total_seats,
                "HouseSeats": screen.house_seats,
                "WheelChairSeats": screen.wheelchair_seats,
                "supported_audio_configs": list(screen.supported_audio_configs),
                "resolution_capability": screen.resolution_capability,
                "supports_3d": screen.supports_3d,
                "server_vendor": screen.server_vendor,
                "server_model": screen.server_model,
                "server_serial": screen.server_serial,
                "has_active_certificate": self._active_certificate(screen) is not None,
                "certificates": [c.model_dump() for c in certs],
                "source": SRC_VEEZI_SCREEN,
            })
        payload["screens"] = screens
        return payload

    @tool
    def list_screens(self, site_id: Optional[str] = None, resolution_capability: Optional[str] = None,
                     supports_3d: Optional[bool] = None, has_active_certificate: Optional[bool] = None,
                     limit: int = 50) -> dict:
        """Find bookable auditoria by capability and certificate readiness.

        Args:
            site_id: Restrict to screens of one site.
            resolution_capability: Filter to 2K or 4K capable screens.
            supports_3d: Filter by 3D capability.
            has_active_certificate: Filter by whether an unexpired certificate is registered.
            limit: Maximum screens returned.

        Returns:
            Dictionary with total_results and screen summaries, or a refusal.
        """
        if site_id is not None and site_id not in self.config.sites:
            return self._refuse(404, "NOT_FOUND", "Site not found.", "site", "notFound",
                                f"No site with id {site_id}.")
        rows = []
        for screen_id in sorted(self.config.screens):
            screen = self.config.screens[screen_id]
            if site_id is not None and screen.site_id != site_id:
                continue
            if resolution_capability is not None and screen.resolution_capability != resolution_capability:
                continue
            if supports_3d is not None and screen.supports_3d != supports_3d:
                continue
            active = self._active_certificate(screen) is not None
            if has_active_certificate is not None and active != has_active_certificate:
                continue
            rows.append({
                "id": screen.id,
                "site_id": screen.site_id,
                "exhibitor_screen_id": screen.exhibitor_screen_id,
                "name": screen.name,
                "screen_number": screen.screen_number,
                "has_custom_layout": screen.has_custom_layout,
                "total_seats": screen.total_seats,
                "house_seats": screen.house_seats,
                "wheelchair_seats": screen.wheelchair_seats,
                "resolution_capability": screen.resolution_capability,
                "supports_3d": screen.supports_3d,
                "supported_audio_configs": list(screen.supported_audio_configs),
                "server_vendor": screen.server_vendor,
                "server_model": screen.server_model,
                "has_active_certificate": active,
                "certificate_ids": sorted(c.id for c in self.config.certificates.values() if c.screen_id == screen.id),
            })
        return {"total_results": len(rows), "screens": rows[: max(int(limit), 0)]}

    @tool
    def register_screen_certificate(self, screen_id: Optional[str] = None, subject_name: Optional[str] = None,
                                    thumbprint: Optional[str] = None, dn_qualifier: Optional[str] = None,
                                    issuer: Optional[str] = None, serial_number: Optional[str] = None,
                                    not_before: Optional[str] = None, not_after: Optional[str] = None) -> dict:
        """Enrol a media block by recording its digital-cinema certificate.

        Args:
            screen_id: Screen the certificate belongs to.
            subject_name: X.509 SubjectName carried into KDMs.
            thumbprint: SHA-1 public-key thumbprint, 40 hex characters.
            dn_qualifier: dnQualifier attribute, which must equal the thumbprint when supplied.
            issuer: Certificate issuer distinguished name.
            serial_number: X.509 serial number.
            not_before: ISO date-time the certificate becomes valid.
            not_after: ISO date-time after which KDM issuance is refused.

        Returns:
            Dictionary with the registered ServerCertificate, or a refusal.
        """
        screen = self.config.screens.get(screen_id or "")
        if screen is None:
            return self._refuse(404, "NOT_FOUND", "Screen not found.", "screen", "notFound",
                                f"No screen with id {screen_id}.")
        if not thumbprint or not _HEX40_RE.match(thumbprint):
            return self._refuse(400, "INVALID_ARGUMENT", "The thumbprint must be 40 hex characters.", "certificate",
                                "thumbprintMalformed", f"thumbprint '{thumbprint}' is not 40 hex characters.")
        if dn_qualifier is not None and dn_qualifier.lower() != thumbprint.lower():
            return self._refuse(400, "INVALID_ARGUMENT", "The dnQualifier must equal the public-key thumbprint.",
                                "certificate", "dnQualifierMismatch",
                                f"dn_qualifier {dn_qualifier} does not match thumbprint {thumbprint}.")
        start = _as_dt(not_before)
        end = _as_dt(not_after)
        if start is None or end is None:
            return self._refuse(400, "INVALID_ARGUMENT", "Certificate validity dates must be ISO date-times.",
                                "certificate", "invalidValue", "not_before and not_after must be ISO-8601 date-times.")
        if end < start:
            return self._refuse(400, "INVALID_ARGUMENT", "The certificate expires before it becomes valid.",
                                "certificate", "invalidValue", f"not_after {not_after} precedes not_before {not_before}.")
        today_dt = self._today_dt()
        if end < today_dt:
            return self._refuse(409, "FAILED_PRECONDITION", "That certificate is already expired.", "certificate",
                                "certificateExpired", f"not_after {not_after} is before today {self.config.profile.today}.")

        for existing in list(self.config.certificates.values()):
            if existing.screen_id == screen.id:
                self.config.certificates.pop(existing.id, None)

        cert_id = self._next_id("cert", "cert_")
        certificate = ServerCertificate(
            id=cert_id, screen_id=screen.id, subject_name=subject_name or "",
            dn_qualifier=thumbprint, thumbprint=thumbprint, issuer=issuer or "",
            serial_number=serial_number or "", not_before=_fmt_dt(start), not_after=_fmt_dt(end),
            is_valid=(start <= today_dt <= end), registered_at=self._now(),
        )
        self.config.certificates[cert_id] = certificate
        self._refresh_screen_certificate(screen)
        self._record_event("certificate.registered", cert_id)
        return certificate.model_dump()

    # ------------------------------------------------------------------ bookings
    @tool
    def create_booking(self, site_id: Optional[str] = None, screen_id: Optional[str] = None,
                       release_window_id: Optional[str] = None, feature_id: Optional[str] = None,
                       composition_id: Optional[str] = None, playdate_start: Optional[str] = None,
                       playdate_end: Optional[str] = None, weeks_booked: int = 1, shows_per_day: int = 4,
                       film_hire_method: Optional[str] = None, distributor_share_pct: Optional[float] = None,
                       weekly_share_pct: Optional[List[float]] = None,
                       distributor_minimum_amount: Optional[float] = None,
                       min_ticket_price: Optional[float] = None, deduct_house_costs: bool = False,
                       exhibitor_ref: Optional[str] = None) -> dict:
        """Contract a screen for a run of weeks under film-hire terms.

        Args:
            site_id: Site the booking is made at.
            screen_id: Screen booked; must belong to site_id.
            release_window_id: ReleaseWindow being programmed.
            feature_id: Title booked.
            composition_id: Validated or packaged CPL of that feature.
            playdate_start: ISO date of the first playdate, inside the window.
            playdate_end: ISO date of the last playdate.
            weeks_booked: Contracted weeks, at least 1.
            shows_per_day: Programming density, at least 1.
            film_hire_method: Settlement method from film_hire_methods.
            distributor_share_pct: Aggregate distributor share percentage; nullable.
            weekly_share_pct: Weekly percentage ladder, at most 10 entries.
            distributor_minimum_amount: Guarantee floor; nullable.
            min_ticket_price: Per-capita guarantee basis; nullable.
            deduct_house_costs: Whether film hire is computed after deducting house costs.
            exhibitor_ref: Exhibitor's own booking number.

        Returns:
            Dictionary with the created Booking and its deadlines, or a refusal.
        """
        site = self.config.sites.get(site_id or "")
        if site is None:
            return self._refuse(404, "NOT_FOUND", "Site not found.", "site", "notFound",
                                f"No site with id {site_id}.")
        screen = self.config.screens.get(screen_id or "")
        if screen is None:
            return self._refuse(404, "NOT_FOUND", "Screen not found.", "screen", "notFound",
                                f"No screen with id {screen_id}.")
        if screen.site_id != site.id:
            return self._refuse(409, "FAILED_PRECONDITION", "The screen does not belong to the site.", "booking",
                                "screenSiteMismatch", f"Screen {screen.id} belongs to {screen.site_id}, not {site.id}.")
        window = self.config.release_windows.get(release_window_id or "")
        if window is None:
            return self._refuse(404, "NOT_FOUND", "Release window not found.", "window", "notFound",
                                f"No window with id {release_window_id}.")
        feature = self.config.features.get(feature_id or "")
        if feature is None:
            return self._refuse(404, "NOT_FOUND", "Feature not found.", "feature", "notFound",
                                f"No feature with id {feature_id}.")
        composition = self.config.compositions.get(composition_id or "")
        if composition is None:
            return self._refuse(404, "NOT_FOUND", "Composition not found.", "dcp", "compositionNotValidated",
                                f"No composition with id {composition_id}.")
        if composition.feature_id != feature.id:
            return self._refuse(409, "FAILED_PRECONDITION", "The composition does not belong to the feature.",
                                "dcp", "compositionNotValidated",
                                f"{composition.id} belongs to {composition.feature_id}.")
        if composition.state not in ("validated", "packaged", "distributed"):
            return self._refuse(409, "FAILED_PRECONDITION", "The composition is not validated.", "dcp",
                                "compositionNotValidated", f"{composition.id} is in state {composition.state}.")

        start = _as_date(playdate_start)
        end = _as_date(playdate_end)
        if start is None or end is None or end < start:
            return self._refuse(400, "INVALID_ARGUMENT", "Playdates must be a valid ISO date range.", "booking",
                                "playdateOutsideWindow", f"{playdate_start}..{playdate_end} is not a valid range.")
        window_start = _as_date(window.window_start)
        window_end = _as_date(window.window_end)
        if window_start is None or window_end is None or start < window_start or end > window_end:
            return self._refuse(409, "FAILED_PRECONDITION", "The playdates fall outside the release window.",
                                "booking", "playdateOutsideWindow",
                                f"{playdate_start}..{playdate_end} is outside {window.window_start}..{window.window_end}.")
        if weeks_booked is None or int(weeks_booked) < 1:
            return self._refuse(400, "INVALID_ARGUMENT", "weeks_booked must be at least 1.", "booking",
                                "invalidValue", "weeks_booked must be >= 1.")
        if shows_per_day is None or int(shows_per_day) < 1:
            return self._refuse(400, "INVALID_ARGUMENT", "shows_per_day must be at least 1.", "booking",
                                "invalidValue", "shows_per_day must be >= 1.")
        if film_hire_method not in _METHOD_REQUIREMENTS:
            return self._refuse(400, "INVALID_ARGUMENT", "Unknown film-hire method.", "booking",
                                "filmHireFieldsMissing", f"film_hire_method '{film_hire_method}' is not registered.")
        ladder = list(weekly_share_pct or [])
        if len(ladder) > 10:
            return self._refuse(400, "INVALID_ARGUMENT", "The weekly ladder is limited to 10 entries.", "booking",
                                "filmHireFieldsMissing", f"weekly_share_pct has {len(ladder)} entries.")
        if distributor_share_pct is not None and not (0 <= float(distributor_share_pct) <= 100):
            return self._refuse(400, "INVALID_ARGUMENT", "The distributor share must be 0-100.", "booking",
                                "filmHireFieldsMissing", f"distributor_share_pct {distributor_share_pct} is out of range.")
        if distributor_minimum_amount is not None and float(distributor_minimum_amount) < 0:
            return self._refuse(400, "INVALID_ARGUMENT", "The minimum amount must be at least 0.", "booking",
                                "filmHireFieldsMissing", "distributor_minimum_amount must be >= 0.")
        if min_ticket_price is not None and float(min_ticket_price) < 0:
            return self._refuse(400, "INVALID_ARGUMENT", "The minimum ticket price must be at least 0.", "booking",
                                "filmHireFieldsMissing", "min_ticket_price must be >= 0.")

        available = {
            "distributor_share_pct": distributor_share_pct is not None,
            "weekly_share_pct": len(ladder) > 0,
            "distributor_minimum_amount": distributor_minimum_amount is not None,
            "min_ticket_price": min_ticket_price is not None,
        }
        for group in _METHOD_REQUIREMENTS[film_hire_method]:
            if not any(available.get(field, False) for field in group):
                return self._refuse(409, "FAILED_PRECONDITION",
                                    "The film-hire method's required terms are missing.", "booking",
                                    "filmHireFieldsMissing",
                                    f"{film_hire_method} requires one of {group}.")

        problems = self._required_capabilities(screen, composition)
        if problems:
            return self._refuse(409, "FAILED_PRECONDITION", "The composition cannot play on the booked screen.",
                                problems[0]["domain"], problems[0]["reason"], problems[0]["message"])

        for other in self.config.bookings.values():
            if other.screen_id != screen.id or other.status in ("declined", "closed"):
                continue
            other_start = _as_date(other.playdate_start)
            other_end = _as_date(other.playdate_end)
            if other_start is None or other_end is None:
                continue
            if start <= other_end and other_start <= end:
                return self._refuse(409, "FAILED_PRECONDITION",
                                    "The screen already has an overlapping booking.", "booking",
                                    "screenOverlap",
                                    f"{other.id} holds {other.playdate_start}..{other.playdate_end} on {screen.id}.")

        booking_id = self._next_id("bkg", "bkg_")
        booking = Booking(
            id=booking_id, exhibitor_ref=exhibitor_ref or "", site_id=site.id, screen_id=screen.id,
            release_window_id=window.id, feature_id=feature.id, composition_id=composition.id,
            playdate_start=start.isoformat(), playdate_end=end.isoformat(),
            weeks_booked=int(weeks_booked), holdover_weeks=0, shows_per_day=int(shows_per_day),
            film_hire_method=film_hire_method,
            distributor_share_pct=(float(distributor_share_pct) if distributor_share_pct is not None else None),
            weekly_share_pct=[float(value) for value in ladder],
            distributor_minimum_amount=(float(distributor_minimum_amount) if distributor_minimum_amount is not None else None),
            min_ticket_price=(float(min_ticket_price) if min_ticket_price is not None else None),
            deduct_house_costs=bool(deduct_house_costs), status="submitted", submitted_at=self._now(),
            confirmed_at=None, decline_reason=None,
        )
        self.config.bookings[booking_id] = booking
        site.booking_ids.append(booking_id)
        if window.status == "planned":
            window.status = "booking_open"
        self._record_event("booking.created", booking_id, feature_id=feature.id,
                           window_id=window.id, booking_id=booking_id)
        payload = booking.model_dump()
        payload["deadlines_created"] = self._confirmation_deadlines(booking)
        return payload

    @tool
    def list_bookings(self, site_id: Optional[str] = None, feature_id: Optional[str] = None,
                      screen_id: Optional[str] = None, status: Optional[str] = None,
                      due_within_hours: Optional[float] = None, limit: int = 50) -> dict:
        """Read the dated booking queue with the next clock attached to each row.

        Args:
            site_id: Restrict to bookings at one site.
            feature_id: Restrict to bookings of one title.
            screen_id: Restrict to bookings on one screen.
            status: Filter by booking status.
            due_within_hours: Only bookings whose next deadline falls inside this horizon.
            limit: Maximum bookings returned.

        Returns:
            Dictionary with total_results and booking rows.
        """
        deadlines = self._iter_deadlines()
        rows = []
        for booking_id in sorted(self.config.bookings):
            booking = self.config.bookings[booking_id]
            if site_id is not None and booking.site_id != site_id:
                continue
            if feature_id is not None and booking.feature_id != feature_id:
                continue
            if screen_id is not None and booking.screen_id != screen_id:
                continue
            if status is not None and booking.status != status:
                continue
            scoped = [row for row in deadlines if row["booking_id"] == booking.id]
            next_due = self._next_due(scoped)
            if due_within_hours is not None:
                if next_due is None:
                    continue
                due_moment = _as_dt(next_due["due_at"])
                if due_moment is None:
                    continue
                horizon = self._today_dt() + timedelta(hours=float(due_within_hours))
                if due_moment > horizon:
                    continue
            rows.append({
                "id": booking.id,
                "exhibitor_ref": booking.exhibitor_ref,
                "site_id": booking.site_id,
                "screen_id": booking.screen_id,
                "feature_id": booking.feature_id,
                "composition_id": booking.composition_id,
                "playdate_start": booking.playdate_start,
                "playdate_end": booking.playdate_end,
                "weeks_booked": booking.weeks_booked,
                "holdover_weeks": booking.holdover_weeks,
                "shows_per_day": booking.shows_per_day,
                "film_hire_method": booking.film_hire_method,
                "status": booking.status,
                "confirmed_at": booking.confirmed_at,
                "next_due": next_due,
            })
        return {"total_results": len(rows), "bookings": rows[: max(int(limit), 0)]}

    @tool
    def confirm_booking(self, booking_id: Optional[str] = None, confirmed_at: Optional[str] = None) -> dict:
        """Bind the exhibitor contract, which releases DCP logistics and the right to issue keys.

        Args:
            booking_id: Booking id from create_booking or list_bookings.
            confirmed_at: ISO date-time of confirmation; defaults to the current simulation time.

        Returns:
            Dictionary with the confirmed Booking and its deadlines, or a refusal.
        """
        booking = self.config.bookings.get(booking_id or "")
        if booking is None:
            return self._refuse(404, "NOT_FOUND", "Booking not found.", "booking", "notFound",
                                f"No booking with id {booking_id}.")
        if booking.status != "submitted":
            return self._refuse(409, "FAILED_PRECONDITION", "Only a submitted booking can be confirmed.",
                                "booking", "invalidState", f"{booking.id} is already {booking.status}.")
        start = _as_date(booking.playdate_start)
        if start is not None and start < self._today():
            return self._refuse(409, "FAILED_PRECONDITION", "The booking's playdates are in the past.", "booking",
                                "playdateInPast",
                                f"playdate_start {booking.playdate_start} precedes today {self.config.profile.today}.")
        screen = self.config.screens.get(booking.screen_id)
        composition = self.config.compositions.get(booking.composition_id)
        if screen is None or composition is None:
            return self._refuse(409, "FAILED_PRECONDITION", "The booking references missing objects.", "booking",
                                "invalidState", f"screen {booking.screen_id} or composition {booking.composition_id} is missing.")
        if composition.audio_config not in screen.supported_audio_configs:
            return self._refuse(409, "FAILED_PRECONDITION", "The screen no longer supports the booked audio.",
                                "booking", "audioConfigUnavailable",
                                f"Screen {screen.id} does not support {composition.audio_config}.")

        stamp = confirmed_at or self._now()
        moment = _as_dt(stamp)
        if moment is None:
            return self._refuse(400, "INVALID_ARGUMENT", "confirmed_at must be an ISO date-time.", "booking",
                                "invalidValue", f"confirmed_at '{confirmed_at}' is not an ISO date-time.")

        booking.status = "confirmed"
        booking.confirmed_at = _fmt_dt(moment)
        window = self.config.release_windows.get(booking.release_window_id)
        if window is not None:
            window.status = "booked"
            window_start = _as_date(window.window_start)
            if window_start is not None and window_start <= self._today():
                window.status = "in_release"
        feature = self.config.features.get(booking.feature_id)
        if feature is not None and window is not None:
            window_start = _as_date(window.window_start)
            if window_start is not None and window_start <= self._today():
                feature.state = "in_release"
        self._record_event("booking.confirmed", booking.id, feature_id=booking.feature_id,
                           window_id=booking.release_window_id, booking_id=booking.id)

        payload = booking.model_dump()
        created = self._confirmation_deadlines(booking, met=True)
        created.extend(row for row in self._iter_deadlines()
                       if row["booking_id"] == booking.id
                       and row["category"] in ("dcp_delivery", "dcp_ingest", "kdm_issue"))
        payload["deadlines_created"] = created
        if window is not None and window.minimum_screens > 0:
            confirmed = len([b for b in self.config.bookings.values()
                             if b.release_window_id == window.id and b.status in ("confirmed", "played")])
            if confirmed < window.minimum_screens:
                payload["warning"] = (
                    f"minimum_screens {window.minimum_screens} is not yet reachable for {window.id}."
                )
        return payload

    @tool
    def extend_booking(self, booking_id: Optional[str] = None, additional_weeks: Optional[int] = None) -> dict:
        """Grant a holdover by extending the run and report the key-coverage gap it creates.

        Args:
            booking_id: Booking id being held over.
            additional_weeks: Number of extra weeks.

        Returns:
            Dictionary with the extended Booking and kdm_coverage_gap, or a refusal.
        """
        booking = self.config.bookings.get(booking_id or "")
        if booking is None:
            return self._refuse(404, "NOT_FOUND", "Booking not found.", "booking", "notFound",
                                f"No booking with id {booking_id}.")
        if booking.status not in ("confirmed", "played"):
            return self._refuse(409, "FAILED_PRECONDITION",
                                "Only a confirmed or played booking can be held over.", "booking",
                                "invalidState", f"{booking.id} is {booking.status}.")
        if additional_weeks is None or int(additional_weeks) < 1:
            return self._refuse(400, "INVALID_ARGUMENT", "additional_weeks must be at least 1.", "booking",
                                "invalidValue", "additional_weeks must be >= 1.")
        window = self.config.release_windows.get(booking.release_window_id)
        if window is None:
            return self._refuse(404, "NOT_FOUND", "Release window not found.", "window", "notFound",
                                f"No window with id {booking.release_window_id}.")
        if not window.holdover_allowed:
            return self._refuse(409, "FAILED_PRECONDITION", "The release window does not allow holdover.",
                                "booking", "holdoverNotAllowed", f"{window.id} has holdover_allowed false.")
        if booking.status == "played" and not self._reports_for_booking(booking.id):
            return self._refuse(409, "FAILED_PRECONDITION",
                                "A played booking needs at least one box-office report before a holdover.",
                                "booking", "boxOfficeUnreported",
                                f"{booking.id} has no box-office report for its played weeks.")
        end = _as_date(booking.playdate_end)
        window_end = _as_date(window.window_end)
        if end is None or window_end is None:
            return self._refuse(400, "INVALID_ARGUMENT", "The booking has no valid playdate range.", "booking",
                                "invalidValue", "playdate_end must be an ISO date.")
        new_end = end + timedelta(days=7 * int(additional_weeks))
        if new_end > window_end:
            return self._refuse(409, "FAILED_PRECONDITION", "The holdover would exceed the release window.",
                                "booking", "windowEndExceeded",
                                f"Extending to {new_end.isoformat()} exceeds window_end {window.window_end}.")
        for other in self.config.bookings.values():
            if other.id == booking.id or other.screen_id != booking.screen_id:
                continue
            if other.status in ("declined", "closed"):
                continue
            other_start = _as_date(other.playdate_start)
            other_end = _as_date(other.playdate_end)
            if other_start is None or other_end is None:
                continue
            if end < other_start <= new_end:
                return self._refuse(409, "FAILED_PRECONDITION", "The holdover collides with another booking.",
                                    "booking", "windowEndExceeded",
                                    f"{other.id} holds {other.playdate_start}..{other.playdate_end} on {booking.screen_id}.")

        booking.playdate_end = new_end.isoformat()
        booking.holdover_weeks = int(booking.holdover_weeks) + int(additional_weeks)
        self._record_event("booking.extended", booking.id, feature_id=booking.feature_id,
                           window_id=booking.release_window_id, booking_id=booking.id)

        gap = []
        for kdm in sorted(self.config.kdms.values(), key=lambda k: k.id):
            if kdm.booking_id != booking.id or kdm.state == "revoked" or kdm.kdm_type != "exhibition":
                continue
            if self._window_covers(booking, kdm.not_valid_before, kdm.not_valid_after):
                continue
            not_after = _as_dt(kdm.not_valid_after)
            gap.append({
                "kdm_id": kdm.id,
                "screen_id": kdm.screen_id,
                "not_valid_after": kdm.not_valid_after,
                "uncovers_from": (_fmt_date(not_after.date()) if not_after else None),
                "reason": "KDMs must be re-issued before the new playdates.",
            })
        payload = booking.model_dump()
        payload["kdm_coverage_gap"] = {"needs_reissue": gap}
        return payload

    # ------------------------------------------------------------------ KDMs
    @tool
    def issue_kdm(self, booking_id: Optional[str] = None, composition_id: Optional[str] = None,
                  screen_id: Optional[str] = None, kdm_type: str = "exhibition",
                  not_valid_before: Optional[str] = None, not_valid_after: Optional[str] = None,
                  forensic_marking: str = "always") -> dict:
        """Sign one time-boxed key envelope for one composition on one media block.

        Args:
            booking_id: Authorising booking; must be confirmed or played.
            composition_id: Composition addressed; defaults to the booking's composition.
            screen_id: Target screen; defaults to the booking's screen.
            kdm_type: exhibition or d_kdm.
            not_valid_before: ContentKeysNotValidBefore in UTC; defaults to playdate_start minus the lead time.
            not_valid_after: ContentKeysNotValidAfter in UTC; defaults to the last playdate plus one day.
            forensic_marking: always, selective or none.

        Returns:
            Dictionary with the issued Kdm and its deadlines, or a refusal.
        """
        booking = self.config.bookings.get(booking_id or "")
        if booking is None:
            return self._refuse(404, "NOT_FOUND", "Booking not found.", "booking", "notFound",
                                f"No booking with id {booking_id}.")
        if booking.status not in ("confirmed", "played"):
            return self._refuse(409, "FAILED_PRECONDITION", "The booking is not confirmed.", "booking",
                                "bookingNotConfirmed", f"{booking.id} is {booking.status}.")
        if kdm_type not in KDM_TYPES:
            return self._refuse(400, "INVALID_ARGUMENT", "kdm_type must be exhibition or d_kdm.", "kdm",
                                "invalidValue", f"kdm_type '{kdm_type}' is not registered.")
        if forensic_marking not in FORENSIC_MARKING_MODES:
            return self._refuse(400, "INVALID_ARGUMENT", "Unknown forensic marking mode.", "kdm",
                                "invalidValue", f"forensic_marking '{forensic_marking}' is not registered.")
        target_screen_id = screen_id or booking.screen_id
        if target_screen_id != booking.screen_id:
            return self._refuse(409, "FAILED_PRECONDITION",
                                "Keys may only be issued for the booked screen.", "kdm",
                                "formatUnsupported",
                                f"{booking.id} is booked on {booking.screen_id}, not {target_screen_id}.")
        screen = self.config.screens.get(target_screen_id)
        if screen is None:
            return self._refuse(404, "NOT_FOUND", "Screen not found.", "screen", "notFound",
                                f"No screen with id {target_screen_id}.")
        target_composition_id = composition_id or booking.composition_id
        composition = self.config.compositions.get(target_composition_id)
        if composition is None:
            return self._refuse(404, "NOT_FOUND", "Composition not found.", "dcp", "notFound",
                                f"No composition with id {target_composition_id}.")

        problems = self._required_capabilities(screen, composition)
        if problems:
            return self._refuse(409, "FAILED_PRECONDITION", "The composition cannot play on that screen.",
                                problems[0]["domain"], problems[0]["reason"], problems[0]["message"])

        today_dt = self._today_dt()
        certs = self._certificates_for_screen(screen)
        if not certs:
            return self._refuse(409, "FAILED_PRECONDITION",
                                "The screen has no registered media-block certificate.", "dcp",
                                "noActiveCertificate",
                                f"Screen {screen.id} has no registered certificate.")
        certificate = self._active_certificate(screen)
        if certificate is None:
            return self._refuse(409, "FAILED_PRECONDITION",
                                "The media-block certificate has expired.", "dcp", "certificateExpired",
                                f"Screen {screen.id} has no unexpired certificate.")

        offset = self._tz_offset(booking.site_id)
        start_dt = _as_dt(booking.playdate_start) or today_dt
        end_dt = _as_dt(booking.playdate_end) or start_dt
        requirement_before = start_dt - timedelta(hours=offset)
        requirement_after = end_dt + timedelta(days=1) - timedelta(hours=offset)

        nvb = _as_dt(not_valid_before) if not_valid_before else None
        nva = _as_dt(not_valid_after) if not_valid_after else None
        if not_valid_before is not None and nvb is None:
            return self._refuse(400, "INVALID_ARGUMENT", "not_valid_before must be an ISO date-time.", "kdm",
                                "invalidValue", f"not_valid_before '{not_valid_before}' is not an ISO date-time.")
        if not_valid_after is not None and nva is None:
            return self._refuse(400, "INVALID_ARGUMENT", "not_valid_after must be an ISO date-time.", "kdm",
                                "invalidValue", f"not_valid_after '{not_valid_after}' is not an ISO date-time.")
        if nvb is None:
            nvb = start_dt - timedelta(days=self._policy("kdm_issue_lead_days"))
        if nva is None:
            nva = requirement_after
        if nva <= nvb:
            return self._refuse(400, "INVALID_ARGUMENT", "The validity window is empty.", "kdm",
                                "invalidValue", "not_valid_after must follow not_valid_before.")
        if nva <= today_dt:
            return self._refuse(409, "FAILED_PRECONDITION", "The validity window is already in the past.", "kdm",
                                "windowInPast", f"not_valid_after {_fmt_dt(nva)} is before today.")
        if nvb > requirement_before or nva < requirement_after:
            return self._refuse(409, "FAILED_PRECONDITION",
                                "The KDM validity window does not cover the booked playdates.", "dcp",
                                "windowDoesNotCoverPlaydate",
                                f"Window {_fmt_dt(nvb)}..{_fmt_dt(nva)} must span "
                                f"{_fmt_dt(requirement_before)}..{_fmt_dt(requirement_after)} "
                                f"for {booking.id} (screen {screen.id}).")
        validity_days = (nva - nvb).total_seconds() / 86400.0
        if validity_days > self._policy("kdm_max_window_days"):
            return self._refuse(409, "FAILED_PRECONDITION", "The validity window is longer than permitted.", "dcp",
                                "windowTooLong",
                                f"{round(validity_days, 2)} days exceeds the {int(self._policy('kdm_max_window_days'))}-day cap.")

        if composition.encrypted and not composition.essence_key_ids:
            return self._refuse(409, "FAILED_PRECONDITION", "The encrypted composition has no essence key ids.",
                                "dcp", "missingEssenceKeyIds", f"{composition.id} carries no essence key ids.")

        for existing in list(self.config.kdms.values()):
            if existing.composition_id != composition.id or existing.recipient_thumbprint != certificate.thumbprint:
                continue
            if existing.state == "revoked":
                continue
            existing.state = "revoked"
            existing.revoke_reason = "Replaced by a re-issued KDM"
            self._record_event("kdm.revoked", existing.id, feature_id=booking.feature_id,
                               booking_id=existing.booking_id)

        kdm_id = self._next_id("kdm", "kdm_")
        kdm = Kdm(
            id=kdm_id, kdm_type=kdm_type, booking_id=booking.id, composition_id=composition.id,
            cpl_uuid=composition.cpl_uuid, screen_id=screen.id,
            recipient_thumbprint=certificate.thumbprint, recipient_subject_name=certificate.subject_name,
            not_valid_before=_fmt_dt(nvb), not_valid_after=_fmt_dt(nva), validity_days=round(validity_days, 4),
            key_ids=list(composition.essence_key_ids),
            forensic_marking=forensic_marking,
            signature_algorithm="http://www.w3.org/2001/04/xmldsig-more#rsa-sha256",
            signed_by=self.config.profile.kdm_signer_subject,
            covers_playdate=self._window_covers(booking, _fmt_dt(nvb), _fmt_dt(nva)),
            state="issued", issued_at=self._now(), revoke_reason=None,
        )
        self.config.kdms[kdm_id] = kdm
        self._record_event("kdm.issued", kdm_id, feature_id=booking.feature_id,
                           window_id=booking.release_window_id, booking_id=booking.id)

        payload = kdm.model_dump()
        payload["deadlines_created"] = [row for row in self._iter_deadlines()
                                        if row["entity_ref"] == kdm.id and row["category"] == "kdm_window_expiry"]
        return payload

    @tool
    def list_kdms(self, booking_id: Optional[str] = None, screen_id: Optional[str] = None,
                  composition_id: Optional[str] = None, state: Optional[str] = None,
                  expiring_within_hours: Optional[float] = None, limit: int = 50) -> dict:
        """Audit which shows are keyed, with each KDM's coverage verdict and remaining validity.

        Args:
            booking_id: Restrict to KDMs authorising one booking.
            screen_id: Restrict to KDMs addressing one screen.
            composition_id: Restrict to KDMs for one composition.
            state: Filter by KDM state.
            expiring_within_hours: Only KDMs whose not_valid_after falls inside this horizon.
            limit: Maximum KDMs returned.

        Returns:
            Dictionary with total_results and KDM rows.
        """
        today_dt = self._today_dt()
        rows = []
        for kdm_id in sorted(self.config.kdms):
            kdm = self.config.kdms[kdm_id]
            if booking_id is not None and kdm.booking_id != booking_id:
                continue
            if screen_id is not None and kdm.screen_id != screen_id:
                continue
            if composition_id is not None and kdm.composition_id != composition_id:
                continue
            if state is not None and kdm.state != state:
                continue
            not_after = _as_dt(kdm.not_valid_after)
            if expiring_within_hours is not None:
                if not_after is None:
                    continue
                horizon = today_dt + timedelta(hours=float(expiring_within_hours))
                if not_after > horizon:
                    continue
            booking = self.config.bookings.get(kdm.booking_id)
            covers = self._kdm_covers_booking(kdm, booking) if booking is not None else False
            days_remaining = ((not_after - today_dt).total_seconds() / 86400.0) if not_after else 0.0
            rows.append({
                "id": kdm.id,
                "kdm_type": kdm.kdm_type,
                "booking_id": kdm.booking_id,
                "composition_id": kdm.composition_id,
                "cpl_uuid": kdm.cpl_uuid,
                "screen_id": kdm.screen_id,
                "recipient_thumbprint": kdm.recipient_thumbprint,
                "not_valid_before": kdm.not_valid_before,
                "not_valid_after": kdm.not_valid_after,
                "validity_days": kdm.validity_days,
                "covers_playdate": covers,
                "days_remaining": round(days_remaining, 2),
                "state": kdm.state,
                "revoke_reason": kdm.revoke_reason,
            })
        return {"total_results": len(rows), "kdms": rows[: max(int(limit), 0)]}

    @tool
    def revoke_kdm(self, kdm_id: Optional[str] = None, reason: Optional[str] = None) -> dict:
        """Pull a key envelope that should no longer open a show.

        Args:
            kdm_id: KDM to revoke, from issue_kdm or list_kdms.
            reason: Reason recorded on the revoked KDM.

        Returns:
            Dictionary with the revoked Kdm, or a refusal.
        """
        kdm = self.config.kdms.get(kdm_id or "")
        if kdm is None:
            return self._refuse(404, "NOT_FOUND", "KDM not found.", "kdm", "notFound",
                                f"No KDM with id {kdm_id}.")
        if kdm.state not in ("issued", "delivered", "active"):
            return self._refuse(409, "FAILED_PRECONDITION", "An expired or revoked KDM cannot be revoked.",
                                "kdm", "invalidState", f"{kdm.id} is already {kdm.state}.")
        kdm.state = "revoked"
        kdm.revoke_reason = reason or "Revoked by the distribution desk"
        kdm.covers_playdate = False
        self._record_event("kdm.revoked", kdm.id, booking_id=kdm.booking_id)
        booking = self.config.bookings.get(kdm.booking_id)
        payload = kdm.model_dump()
        payload["covers_playdate"] = False
        if booking is not None:
            payload["booking_id"] = booking.id
        return payload

    # ------------------------------------------------------------------ shipments
    @tool
    def create_shipment(self, dcp_package_id: Optional[str] = None, site_id: Optional[str] = None,
                        booking_ids: Optional[List[str]] = None, method: Optional[str] = None,
                        tracking_number: Optional[str] = None) -> dict:
        """Get a released package to the site that will play it.

        Args:
            dcp_package_id: Released package to ship, from create_dcp_package.
            site_id: Destination site.
            booking_ids: Confirmed bookings at that site the package serves.
            method: drive, satellite or e_delivery.
            tracking_number: Carrier reference; required when method is drive.

        Returns:
            Dictionary with the created Shipment, or a refusal.
        """
        package = self.config.dcp_packages.get(dcp_package_id or "")
        if package is None:
            return self._refuse(404, "NOT_FOUND", "DCP package not found.", "dcp", "packageNotReleased",
                                f"No package with id {dcp_package_id}.")
        if package.state != "released":
            return self._refuse(409, "FAILED_PRECONDITION", "Only a released package can be shipped.", "dcp",
                                "packageNotReleased", f"{package.id} is {package.state}.")
        site = self.config.sites.get(site_id or "")
        if site is None:
            return self._refuse(404, "NOT_FOUND", "Site not found.", "site", "notFound",
                                f"No site with id {site_id}.")
        if method not in DELIVERY_METHODS:
            return self._refuse(400, "INVALID_ARGUMENT", "Unknown delivery method.", "shipment",
                                "invalidMethod", f"method '{method}' is not drive/satellite/e_delivery.")
        for booking_value in list(booking_ids or []):
            booking = self.config.bookings.get(booking_value)
            if booking is None:
                return self._refuse(404, "NOT_FOUND", "Booking not found.", "booking", "notFound",
                                    f"No booking with id {booking_value}.")
            if booking.status not in ("confirmed", "played"):
                return self._refuse(409, "FAILED_PRECONDITION",
                                    "Only confirmed bookings can be served by a shipment.", "shipment",
                                    "bookingSiteMismatch", f"{booking.id} is {booking.status}.")
            if booking.site_id != site.id:
                return self._refuse(409, "FAILED_PRECONDITION", "A booking is not at the destination site.",
                                    "shipment", "bookingSiteMismatch",
                                    f"{booking.id} is at {booking.site_id}, not {site.id}.")
        if method == "drive" and not tracking_number:
            return self._refuse(409, "FAILED_PRECONDITION", "A drive shipment requires a tracking number.",
                                "shipment", "trackingRequired", "method 'drive' requires tracking_number.")

        shipped = _as_dt(self._now()) or self._today_dt()
        arrival = shipped + timedelta(days=self._policy("shipment_transit_days"))
        shipment_id = self._next_id("shp", "shp_")
        shipment = Shipment(
            id=shipment_id, dcp_package_id=package.id, site_id=site.id,
            booking_ids=list(booking_ids or []), method=method, tracking_number=tracking_number,
            shipped_at=_fmt_dt(shipped), expected_arrival=_fmt_date(arrival.date()),
            received_at=None, ingested_at=None, ingested_verified=False, state="in_transit",
        )
        self.config.shipments[shipment_id] = shipment
        for composition_id in package.composition_ids:
            composition = self.config.compositions.get(composition_id)
            if composition is not None and composition.state in ("validated", "packaged"):
                composition.state = "distributed"
        self._record_event("shipment.created", shipment_id, booking_id=(booking_ids[0] if booking_ids else None))
        payload = shipment.model_dump()
        payload["dcp_name"] = package.dcp_name
        return payload

    @tool
    def record_delivery_receipt(self, shipment_id: Optional[str] = None, received_at: Optional[str] = None,
                                ingested_at: Optional[str] = None, ingested_verified: bool = False) -> dict:
        """Prove receipt and ingest of a package at the site.

        Args:
            shipment_id: Shipment from create_shipment.
            received_at: ISO date-time the exhibitor received the package; defaults to now.
            ingested_at: ISO date-time the package was loaded into the media block; omit to record receipt only.
            ingested_verified: Set true only with a confirmed ingest.

        Returns:
            Dictionary with the Shipment and its deadlines, or a refusal.
        """
        shipment = self.config.shipments.get(shipment_id or "")
        if shipment is None:
            return self._refuse(404, "NOT_FOUND", "Shipment not found.", "shipment", "notFound",
                                f"No shipment with id {shipment_id}.")
        if shipment.state in ("ingested", "failed"):
            return self._refuse(409, "FAILED_PRECONDITION", "The shipment is already closed.", "shipment",
                                "invalidState", f"{shipment.id} is {shipment.state}.")
        shipped = _as_dt(shipment.shipped_at)
        if shipment.state == "in_transit":
            stamp = received_at or self._now()
            moment = _as_dt(stamp)
            if moment is None:
                return self._refuse(400, "INVALID_ARGUMENT", "received_at must be an ISO date-time.", "shipment",
                                    "invalidValue", f"received_at '{received_at}' is not an ISO date-time.")
            if shipped is not None and moment < shipped:
                return self._refuse(409, "FAILED_PRECONDITION", "The receipt cannot precede dispatch.",
                                    "shipment", "receivedBeforeShip",
                                    f"received_at {_fmt_dt(moment)} precedes shipped_at {shipment.shipped_at}.")
            shipment.received_at = _fmt_dt(moment)
            shipment.state = "received"
            self._record_event("shipment.received", shipment.id,
                               booking_id=(shipment.booking_ids[0] if shipment.booking_ids else None))

        if ingested_at:
            moment = _as_dt(ingested_at)
            if moment is None:
                return self._refuse(400, "INVALID_ARGUMENT", "ingested_at must be an ISO date-time.", "shipment",
                                    "invalidValue", f"ingested_at '{ingested_at}' is not an ISO date-time.")
            received = _as_dt(shipment.received_at)
            if received is not None and moment < received:
                return self._refuse(409, "FAILED_PRECONDITION", "The ingest cannot precede receipt.", "shipment",
                                    "receivedBeforeShip",
                                    f"ingested_at {_fmt_dt(moment)} precedes received_at {shipment.received_at}.")
            shipment.ingested_at = _fmt_dt(moment)
            shipment.ingested_verified = bool(ingested_verified)
            if ingested_verified:
                shipment.state = "ingested"
                self._record_event("shipment.ingested", shipment.id,
                                   booking_id=(shipment.booking_ids[0] if shipment.booking_ids else None))

        payload = shipment.model_dump()
        booking_id = shipment.booking_ids[0] if shipment.booking_ids else None
        created = []
        for row in self._iter_deadlines():
            if row["category"] != "dcp_ingest":
                continue
            if row["entity_ref"] == (booking_id or shipment.id):
                created.append(row)
        payload["deadlines_created"] = created
        return payload

    # ------------------------------------------------------------------ box office and settlement
    @tool
    def record_box_office(self, booking_id: Optional[str] = None, week_ending: Optional[str] = None,
                          admissions: Optional[int] = None, gross_receipts: Optional[float] = None,
                          currency: Optional[str] = None) -> dict:
        """Capture the exhibitor's weekly statement of admissions and gross.

        Args:
            booking_id: Confirmed or played booking being reported.
            week_ending: ISO date of the reported Sunday inside the playdate range.
            admissions: Tickets sold, at least 0.
            gross_receipts: Box-office gross, at least 0.
            currency: ISO-4217 code; defaults to the desk currency.

        Returns:
            Dictionary with the BoxOfficeReport and its deadlines, or a refusal.
        """
        booking = self.config.bookings.get(booking_id or "")
        if booking is None:
            return self._refuse(404, "NOT_FOUND", "Booking not found.", "booking", "bookingNotFound",
                                f"No booking with id {booking_id}.")
        if booking.status not in ("confirmed", "played"):
            return self._refuse(409, "FAILED_PRECONDITION", "Only a confirmed or played booking is reported.",
                                "box_office", "bookingNotFound", f"{booking.id} is {booking.status}.")
        sunday = _as_date(week_ending)
        if sunday is None or sunday.weekday() != 6:
            return self._refuse(400, "INVALID_ARGUMENT", "week_ending must be a Sunday.", "box_office",
                                "weekOutsidePlaydate", f"week_ending '{week_ending}' is not a Sunday.")
        start = _as_date(booking.playdate_start)
        end = _as_date(booking.playdate_end)
        if start is None or end is None or sunday < start or sunday > end:
            return self._refuse(409, "FAILED_PRECONDITION", "The reported week falls outside the playdates.",
                                "box_office", "weekOutsidePlaydate",
                                f"week_ending {week_ending} is outside {booking.playdate_start}..{booking.playdate_end}.")
        if admissions is None or int(admissions) < 0:
            return self._refuse(400, "INVALID_ARGUMENT", "admissions must be at least 0.", "box_office",
                                "invalidValue", "admissions must be >= 0.")
        if gross_receipts is None or float(gross_receipts) < 0:
            return self._refuse(400, "INVALID_ARGUMENT", "gross_receipts must be at least 0.", "box_office",
                                "invalidValue", "gross_receipts must be >= 0.")
        if self._report_for_week(booking.id, sunday.isoformat()) is not None:
            existing = self._report_for_week(booking.id, sunday.isoformat())
            return self._refuse(409, "FAILED_PRECONDITION", "A report already exists for that week.", "box_office",
                                "duplicateWeek",
                                f"{existing.id} already covers week_ending {sunday.isoformat()} for {booking.id}.")
        desk_currency = self.config.profile.currency
        if currency is not None and currency.upper() != desk_currency.upper():
            return self._refuse(409, "FAILED_PRECONDITION", "The report currency does not match the desk's.",
                                "box_office", "currencyMismatch",
                                f"currency {currency} does not match desk currency {desk_currency}.")

        week_number = self._week_number(booking, sunday)
        gross = float(gross_receipts)
        tickets = int(admissions)
        rental = self._week_rental(booking, week_number, tickets, gross)
        average = (gross / tickets) if tickets else 0.0

        report_id = self._next_id("bor", "bor_")
        report = BoxOfficeReport(
            id=report_id, booking_id=booking.id, week_ending=sunday.isoformat(), admissions=tickets,
            gross_receipts=round(gross, 2), currency=desk_currency,
            average_ticket_price=round(average, 4), film_rental_due=rental,
            reported_at=self._now(), status="received",
        )
        self.config.box_office_reports[report_id] = report
        if booking.status == "confirmed" and start is not None and start <= self._today():
            booking.status = "played"
        self._record_event("box_office.recorded", report_id, feature_id=booking.feature_id,
                           window_id=booking.release_window_id, booking_id=booking.id)

        payload = report.model_dump()
        payload["deadlines_created"] = [row for row in self._iter_deadlines()
                                        if row["entity_ref"] == report.id and row["category"] == "on_account_payment"]
        return payload

    @tool
    def get_booking_settlement(self, booking_id: Optional[str] = None) -> dict:
        """Compute the film rental owed for a booking under its own hire method.

        Args:
            booking_id: Booking to settle, from create_booking or list_bookings.

        Returns:
            Dictionary with the settled weeks, totals and unreported weeks, or a refusal.
        """
        booking = self.config.bookings.get(booking_id or "")
        if booking is None:
            return self._refuse(404, "NOT_FOUND", "Booking not found.", "booking", "notFound",
                                f"No booking with id {booking_id}.")
        reports = self._reports_for_booking(booking.id)
        weeks = []
        on_account_total = 0.0
        settled_total = 0.0
        for report in reports:
            sunday = _as_date(report.week_ending)
            if sunday is None:
                continue
            week_number = self._week_number(booking, sunday)
            share = self._week_share_pct(booking, week_number)
            weeks.append({
                "week_ending": report.week_ending,
                "admissions": report.admissions,
                "gross_receipts": report.gross_receipts,
                "share_pct": round(share, 4),
                "film_rental_due": report.film_rental_due,
                "status": report.status,
            })
            on_account_total += report.film_rental_due
            if report.status == "settled":
                settled_total += report.film_rental_due

        contract_floor = 0.0
        if booking.film_hire_method in (
            "distributor_fixed_amount_contract", "minimum_guarantee_by_contract",
            "minimum_average_guarantee_per_capita", "minimum_guarantee_combined_aggregate",
            "minimum_guarantee_comparative_aggregate", "minimum_guarantee_dual_level",
            "minimum_guarantee_by_week",
        ):
            contract_floor = float(booking.distributor_minimum_amount or 0.0)
        contract_to_date = round(max(on_account_total, contract_floor), 2)
        on_account_total = round(on_account_total, 2)
        outstanding = round(contract_to_date - settled_total, 2)

        reported_weeks = {report.week_ending for report in reports}
        unreported = [
            sunday.isoformat()
            for sunday in _sundays_between(_as_date(booking.playdate_start), _as_date(booking.playdate_end))
            if sunday.isoformat() not in reported_weeks
        ]

        if not any(event for event in self.config.events.values()
                   if event.type == "settlement.computed" and event.payload_ref == booking.id):
            self._record_event("settlement.computed", booking.id, feature_id=booking.feature_id,
                               window_id=booking.release_window_id, booking_id=booking.id)

        return {
            "booking_id": booking.id,
            "method": booking.film_hire_method,
            "weeks": weeks,
            "on_account_total": on_account_total,
            "contract_to_date": contract_to_date,
            "outstanding_balance": outstanding,
            "unreported_weeks": unreported,
        }

    # ------------------------------------------------------------------ deadlines and compliance
    @tool
    def list_deadlines(self, feature_id: Optional[str] = None, booking_id: Optional[str] = None,
                       category: Optional[str] = None, horizon_hours: float = 72,
                       include_overdue: bool = True) -> dict:
        """Recompute the dated obligation inventory across the whole desk.

        Args:
            feature_id: Restrict to deadlines scoped to one feature.
            booking_id: Restrict to deadlines scoped to one booking.
            category: Filter by deadline_categories value.
            horizon_hours: Only deadlines falling inside this horizon.
            include_overdue: Include deadlines whose hours_remaining is negative.

        Returns:
            Dictionary with as_of and the recomputed deadlines.
        """
        if category is not None and category not in DEADLINE_CATEGORIES:
            return self._refuse(400, "INVALID_ARGUMENT", "Unknown deadline category.", "deadline",
                                "invalidCategory", f"category '{category}' is not a deadline category.")
        rows = self._iter_deadlines()
        if feature_id is not None:
            rows = [row for row in rows if row["feature_id"] == feature_id]
        if booking_id is not None:
            rows = [row for row in rows if row["booking_id"] == booking_id]
        if category is not None:
            rows = [row for row in rows if row["category"] == category]
        if not include_overdue:
            rows = [row for row in rows if row["hours_remaining"] >= 0]
        rows = [row for row in rows if row["hours_remaining"] <= float(horizon_hours)]
        return {"as_of": self.config.profile.today, "deadlines": rows}

    @tool
    def check_distribution_compliance(self, window_id: Optional[str] = None, booking_id: Optional[str] = None,
                                      horizon_hours: float = 48) -> dict:
        """Reconcile naming, keys, certificates, ingests, bookings, reporting and settlement.

        Args:
            window_id: Scope the check to one release window.
            booking_id: Scope the check to one booking.
            horizon_hours: Horizon in which upcoming obligations are treated as imminent.

        Returns:
            Dictionary with as_of, scope, violations and warnings, or a refusal.
        """
        if window_id is not None and window_id not in self.config.release_windows:
            return self._refuse(404, "NOT_FOUND", "Compliance scope not found.", "window", "notFound",
                                f"No window with id {window_id}.")
        if booking_id is not None and booking_id not in self.config.bookings:
            return self._refuse(404, "NOT_FOUND", "Compliance scope not found.", "booking", "notFound",
                                f"No booking with id {booking_id}.")

        today = self._today()
        today_dt = self._today_dt()
        horizon = today_dt + timedelta(hours=float(horizon_hours))
        violations: List[dict] = []
        warnings: List[dict] = []

        bookings = list(self.config.bookings.values())
        if booking_id is not None:
            bookings = [b for b in bookings if b.id == booking_id]
        elif window_id is not None:
            bookings = [b for b in bookings if b.release_window_id == window_id]

        composition_scope = set()
        for booking in bookings:
            composition_scope.add(booking.composition_id)

        for booking in sorted(bookings, key=lambda b: b.id):
            start = _as_date(booking.playdate_start)
            end = _as_date(booking.playdate_end)
            screen = self.config.screens.get(booking.screen_id)
            composition = self.config.compositions.get(booking.composition_id)

            imminent = start is not None and start <= horizon.date()

            if booking.status == "submitted":
                entry = {
                    "code": "BOOKING_UNCONFIRMED",
                    "message": (f"Booking {booking.id} on screen {booking.screen_id} is still submitted; "
                                "no keys can be issued and the window does not cover it."),
                    "regulation_or_source": SRC_KDM,
                    "entity_ref": booking.id,
                }
                (violations if imminent else warnings).append(entry)
                continue

            if composition is not None:
                problems = self._required_capabilities(screen, composition) if screen is not None else []
                for problem in problems:
                    violations.append({
                        "code": "FORMAT_UNSUPPORTED",
                        "message": problem["message"],
                        "regulation_or_source": SRC_ISDCF,
                        "entity_ref": booking.id,
                    })

            certificates = self._certificates_for_screen(screen) if screen is not None else []
            if screen is not None:
                active = self._active_certificate(screen)
                if not certificates:
                    violation = {
                        "code": "CERTIFICATE_MISSING",
                        "message": f"Screen {screen.id} has no registered media-block certificate; no KDM can be issued.",
                        "regulation_or_source": SRC_KDM,
                        "entity_ref": screen.id,
                    }
                    (violations if imminent else warnings).append(violation)
                elif active is None:
                    expired = certificates[-1]
                    violations.append({
                        "code": "CERTIFICATE_EXPIRED",
                        "message": (f"Certificate {expired.id} for screen {screen.id} expired "
                                    f"{expired.not_after}; a KDM cannot be issued after expiry."),
                        "regulation_or_source": SRC_KDM,
                        "entity_ref": expired.id,
                    })
                else:
                    not_after = _as_dt(active.not_after)
                    warn_days = self._policy("certificate_warning_days")
                    if not_after is not None and not_after <= today_dt + timedelta(days=warn_days):
                        warnings.append({
                            "code": "CERTIFICATE_EXPIRING",
                            "message": (f"Certificate {active.id} for screen {screen.id} expires "
                                        f"{active.not_after}; a KDM cannot be issued after expiry."),
                            "regulation_or_source": SRC_KDM,
                            "entity_ref": active.id,
                        })

            kdms = [kdm for kdm in self.config.kdms.values() if kdm.booking_id == booking.id]
            covering = [kdm for kdm in kdms if self._kdm_covers_booking(kdm, booking)]
            for kdm in sorted(kdms, key=lambda k: k.id):
                if kdm.state == "revoked" or kdm.kdm_type != "exhibition":
                    continue
                if kdm.validity_days > self._policy("kdm_max_window_days"):
                    violations.append({
                        "code": "KDM_WINDOW_EXCEEDS_MAX",
                        "message": (f"{kdm.id} is valid for {kdm.validity_days} days, above the "
                                    f"{int(self._policy('kdm_max_window_days'))}-day cap."),
                        "regulation_or_source": SRC_KDM_CERTS,
                        "entity_ref": kdm.id,
                    })
                if kdm not in covering:
                    entry = {
                        "code": "KDM_WINDOW_TOO_SHORT",
                        "message": (f"{kdm.id} covers {kdm.not_valid_before}-{kdm.not_valid_after} but booking "
                                    f"{booking.id} runs to {booking.playdate_end} on screen {booking.screen_id}; "
                                    "the window closes before the last playdate (only a show already in progress "
                                    "may continue, and only for 6 hours)."),
                        "regulation_or_source": SRC_KDM_CERTS,
                        "entity_ref": kdm.id,
                    }
                    (violations if imminent else warnings).append(entry)
            if not covering:
                entry = {
                    "code": "KDM_MISSING",
                    "message": (f"Booking {booking.id} on screen {booking.screen_id} has no exhibition KDM "
                                f"covering {booking.playdate_start}..{booking.playdate_end}."),
                    "regulation_or_source": SRC_KDM_CERTS,
                    "entity_ref": booking.id,
                }
                (violations if imminent else warnings).append(entry)

            shipments = self._shipments_for_booking(booking.id)
            if not shipments:
                entry = {
                    "code": "DCP_NOT_SHIPPED",
                    "message": (f"No DCP package has been shipped to {booking.site_id} for booking "
                                f"{booking.id}; playdate_start is {booking.playdate_start}."),
                    "regulation_or_source": SRC_INGEST,
                    "entity_ref": booking.id,
                }
                (violations if imminent else warnings).append(entry)
            for shipment in shipments:
                if shipment.ingested_verified:
                    continue
                package = self.config.dcp_packages.get(shipment.dcp_package_id)
                entry = {
                    "code": "DCP_NOT_INGESTED",
                    "message": (f"Package {shipment.dcp_package_id} for {shipment.site_id} was received "
                                f"{shipment.received_at or 'not yet'} but no verified ingest has been recorded; "
                                f"playdate_start is {booking.playdate_start}."),
                    "regulation_or_source": SRC_INGEST,
                    "entity_ref": shipment.id,
                }
                (violations if imminent else warnings).append(entry)
                _ = package

            if booking.status == "confirmed" and start is not None and end is not None:
                window = self.config.release_windows.get(booking.release_window_id)
                if window is not None and window.holdover_allowed:
                    decision_due = end - timedelta(days=int(self._policy("holdover_decision_days_before_end")))
                    if today <= decision_due <= today + timedelta(days=7):
                        warnings.append({
                            "code": "HOLDOVER_DECISION_PENDING",
                            "message": (f"Booking {booking.id} reaches playdate_end {booking.playdate_end}; the "
                                        "holdover decision is due 3 days before end and any extension requires new "
                                        "or extended KDMs."),
                            "regulation_or_source": SRC_ONACCOUNT,
                            "entity_ref": booking.id,
                        })

            report_days = int(self._policy("box_office_report_days_after_week_end"))
            reported = {report.week_ending for report in self._reports_for_booking(booking.id)}
            for sunday in _sundays_between(start, end):
                if sunday.isoformat() in reported:
                    continue
                due = datetime(sunday.year, sunday.month, sunday.day, tzinfo=timezone.utc) + timedelta(days=report_days)
                if due <= today_dt:
                    violations.append({
                        "code": "BOX_OFFICE_REPORT_OVERDUE",
                        "message": (f"Booking {booking.id} ({booking.status}) has no report for week ending "
                                    f"{sunday.isoformat()}, which was due {report_days} days after week end."),
                        "regulation_or_source": SRC_BOXOFFICE,
                        "entity_ref": booking.id,
                    })

            for report in self._reports_for_booking(booking.id):
                sunday = _as_date(report.week_ending)
                if sunday is None:
                    continue
                week_number = self._week_number(booking, sunday)
                week_start = (_as_dt(booking.playdate_start) or today_dt) + timedelta(days=7 * (week_number - 1))
                due = week_start + timedelta(days=self._policy("on_account_payment_days_after_week_start"))
                if due <= today_dt and report.status != "settled":
                    violations.append({
                        "code": "ON_ACCOUNT_PAYMENT_OVERDUE",
                        "message": (f"The on-account estimate of {report.film_rental_due} for the week beginning "
                                    f"{_fmt_date(week_start.date())} was due {_fmt_date(due.date())}."),
                        "regulation_or_source": SRC_ONACCOUNT,
                        "entity_ref": report.id,
                    })

        for composition_id in sorted(self.config.compositions):
            composition = self.config.compositions[composition_id]
            if composition_scope and composition.id not in composition_scope and window_id is None:
                continue
            if window_id is not None or booking_id is not None:
                if composition.feature_id not in {b.feature_id for b in bookings}:
                    continue
            parsed = _parse_dcpc(composition.content_title_text)
            if not parsed["fields_valid"]:
                warnings.append({
                    "code": "COMPOSITION_NAME_INVALID",
                    "message": (f"Composition {composition.id} carries a ContentTitleText that fails the ISDCF "
                                "naming convention."),
                    "regulation_or_source": SRC_DCNC,
                    "entity_ref": composition.id,
                })
            if composition.package_type == "VF":
                ov = self.config.compositions.get(composition.referenced_ov_id or "")
                if ov is None:
                    warnings.append({
                        "code": "VF_WITHOUT_OV_IN_WINDOW",
                        "message": (f"Composition {composition.id} is a VF but no OV with the same version number "
                                    f"is registered for {composition.feature_id}."),
                        "regulation_or_source": SRC_DCNC,
                        "entity_ref": composition.id,
                    })

        return {
            "as_of": today.isoformat(),
            "scope": {"window_id": window_id, "booking_id": booking_id},
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = TheatricalReleaseDistributionDesk
