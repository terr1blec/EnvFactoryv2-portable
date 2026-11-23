"""American Sport Horse Registry — registrar console for the Bluegrass breeding network.

The registry owns the ASH studbook reference, adjudicates versioned foal registration
applications received from Bluegrass Broodmare Farm, and exports versioned registration
certificates (REGISTERED / CORRECTED / VOID).  It never receives clinical, semen or
embryo records.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Closed vocabularies
# --------------------------------------------------------------------------- #

BreedingMethod = Literal["AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER"]
ApplicationStatus = Literal["SUBMITTED", "NEEDS_INFO", "APPROVED", "DENIED", "WITHDRAWN"]
DecisionOutcome = Literal["APPROVED", "NEEDS_INFO", "DENIED"]
CertificateStatus = Literal["REGISTERED", "CORRECTED", "VOID"]
AnimalSex = Literal["MARE", "STALLION"]
CurrencyCode = Literal["USD"]
ReasonCode = Literal[
    "REGISTRY_MISMATCH",
    "DAM_NOT_IN_STUDBOOK",
    "SIRE_NOT_IN_STUDBOOK",
    "FOAL_NOT_YET_BORN",
    "NAME_IN_USE",
    "NAME_INVALID_FORMAT",
    "EMBRYO_REFERENCE_INCOMPLETE",
    "FEE_AMOUNT_MISMATCH",
    "DUPLICATE_REGISTRATION",
    "APPLICATION_WITHDRAWN",
    "APPLICATION_VERSION_NOT_CURRENT",
]
VoidReason = Literal[
    "WRONG_ANIMAL_IDENTITY",
    "WRONG_PARENTAGE",
    "AUTHORIZING_VERSION_SUPERSEDED",
    "DUPLICATE_REGISTRATION",
    "ISSUED_IN_ERROR",
]

BREEDING_METHODS: Tuple[str, ...] = ("AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER")
APPLICATION_STATUSES: Tuple[str, ...] = (
    "SUBMITTED",
    "NEEDS_INFO",
    "APPROVED",
    "DENIED",
    "WITHDRAWN",
)
DECISION_OUTCOMES: Tuple[str, ...] = ("APPROVED", "NEEDS_INFO", "DENIED")
CERTIFICATE_STATUSES: Tuple[str, ...] = ("REGISTERED", "CORRECTED", "VOID")
REASON_CODES: Tuple[str, ...] = (
    "REGISTRY_MISMATCH",
    "DAM_NOT_IN_STUDBOOK",
    "SIRE_NOT_IN_STUDBOOK",
    "FOAL_NOT_YET_BORN",
    "NAME_IN_USE",
    "NAME_INVALID_FORMAT",
    "EMBRYO_REFERENCE_INCOMPLETE",
    "FEE_AMOUNT_MISMATCH",
    "DUPLICATE_REGISTRATION",
    "APPLICATION_WITHDRAWN",
    "APPLICATION_VERSION_NOT_CURRENT",
)
VOID_REASONS: Tuple[str, ...] = (
    "WRONG_ANIMAL_IDENTITY",
    "WRONG_PARENTAGE",
    "AUTHORIZING_VERSION_SUPERSEDED",
    "DUPLICATE_REGISTRATION",
    "ISSUED_IN_ERROR",
)

FOAL_REGISTRATION_FEE = 125.0
REGISTRY_ID = "REG-ASH"

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REGISTRATION_NUMBER_RE = re.compile(r"^ASH-\d{4}-\d{6}$")

DEFAULT_CURRENT_TIME = "2026-03-02T13:00:00+00:00"


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #

def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str) or not DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_ts(value) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class _USEasternFallback(tzinfo):
    """America/New_York daylight-saving rules, used only when tzdata is unavailable."""

    @staticmethod
    def _nth_sunday(year: int, month: int, n: int) -> date:
        first = date(year, month, 1)
        offset = (6 - first.weekday()) % 7
        return date(year, month, 1 + offset + 7 * (n - 1))

    def _is_dst(self, moment: date) -> bool:
        return self._nth_sunday(moment.year, 3, 2) <= moment < self._nth_sunday(moment.year, 11, 1)

    def utcoffset(self, dt):
        moment = dt.replace(tzinfo=None).date() if dt is not None else date(2000, 1, 1)
        return timedelta(hours=-4) if self._is_dst(moment) else timedelta(hours=-5)

    def dst(self, dt):
        return timedelta(hours=1) if self.utcoffset(dt) == timedelta(hours=-4) else timedelta(0)

    def tzname(self, dt):
        return "EDT" if self.utcoffset(dt) == timedelta(hours=-4) else "EST"


def _resolve_tz(tz_name: str):
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(tz_name)
    except Exception:
        if tz_name in ("America/New_York", "US/Eastern"):
            return _USEasternFallback()
        return timezone.utc


def _local_date(timestamp: str, tz_name: str) -> Optional[date]:
    parsed = _parse_ts(timestamp)
    if parsed is None:
        return None
    return parsed.astimezone(_resolve_tz(tz_name)).date()


def _utc_stamp(timestamp: str) -> str:
    parsed = _parse_ts(timestamp) or _parse_ts(DEFAULT_CURRENT_TIME)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_name(value: str) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).casefold()


def _name_format_ok(value: str) -> bool:
    if not isinstance(value, str):
        return False
    normalized = " ".join(value.split())
    if not (1 <= len(normalized) <= 20):
        return False
    if not any(ch.isalpha() for ch in normalized):
        return False
    if normalized.replace(" ", "").isdigit():
        return False
    tokens = [token for token in re.split(r"[^A-Za-z]+", normalized) if token]
    if tokens and all(len(token) == 1 for token in tokens):
        return False
    return True


def _application_key(registration_application_id: str, version: int) -> str:
    return f"{registration_application_id}#{version}"


def _certificate_key(registration_certificate_id: str, version: int) -> str:
    return f"{registration_certificate_id}#{version}"


# --------------------------------------------------------------------------- #
# Seed reference data (registry-owned studbook; no public tool creates these)
# --------------------------------------------------------------------------- #

def _default_registered_animals() -> Dict[str, "RegisteredAnimal"]:
    rows = [
        RegisteredAnimal(
            animal_id="MARE-2019-0032",
            registered_name="Willow's Song",
            sex="MARE",
            registration_number="ASH-2019-000051",
            admitted_date="2019-04-10",
        ),
        RegisteredAnimal(
            animal_id="STL-2018-0007",
            registered_name="Bluegrass Thunder",
            sex="STALLION",
            registration_number="ASH-2018-000012",
            admitted_date="2018-03-22",
        ),
        RegisteredAnimal(
            animal_id="MARE-2021-0006",
            registered_name="Fayette Sunrise",
            sex="MARE",
            registration_number="ASH-2021-000108",
            admitted_date="2021-05-02",
        ),
        RegisteredAnimal(
            animal_id="MARE-2026-0147",
            registered_name="Rosewood Bell",
            sex="MARE",
            registration_number="ASH-2021-000112",
            admitted_date="2021-05-14",
        ),
        RegisteredAnimal(
            animal_id="STL-2021-0045",
            registered_name="Keeneland Echo",
            sex="STALLION",
            registration_number="ASH-2021-000119",
            admitted_date="2021-05-20",
        ),
        RegisteredAnimal(
            animal_id="STL-2026-0021",
            registered_name="Cedar's Comet",
            sex="STALLION",
            registration_number="ASH-2019-000048",
            admitted_date="2019-04-02",
        ),
    ]
    return {row.animal_id: row for row in rows}


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #

class RegistrationApplicationVersion(BaseModel):
    """One immutable received registration-application wire version."""

    registration_application_id: str = Field(
        description="Stable producer business ID of the application (e.g. REG-2027-0007)."
    )
    version: int = Field(
        ge=1, description="1 for the first received version, incremented by 1 per later version."
    )
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version, or null for version 1."
    )
    registry_id: str = Field(
        description="Registry addressed by the application; REG-ASH is the only eligible value."
    )
    farm_id: str = Field(description="Applicant farm ID (e.g. FRM-001).")
    foal_id: str = Field(description="Animal identity of the foal being registered.")
    foal_name: str = Field(description="Requested registered name, retained verbatim.")
    sire_id: str = Field(description="Stallion identity declared by the applicant.")
    dam_id: str = Field(description="Mare identity declared by the applicant.")
    birth_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/New_York calendar date of birth (YYYY-MM-DD).",
    )
    breeding_method: BreedingMethod = Field(
        description="AI_FRESH_COOLED, AI_FROZEN or LIVE_COVER."
    )
    embryo_report_id: Optional[str] = Field(
        default=None, description="Declared lab embryo report ID, or null when none is declared."
    )
    embryo_report_version: Optional[int] = Field(
        default=None, ge=1, description="Declared embryo report version, null exactly when the ID is null."
    )
    fee_amount: float = Field(
        allow_inf_nan=False,
        description="Applicant-declared USD fee decimal, retained exactly as received.",
    )
    currency: CurrencyCode = Field(description="Currency code; USD is the only accepted value.")
    status: ApplicationStatus = Field(
        description="Producer-declared status: SUBMITTED, NEEDS_INFO, APPROVED, DENIED or WITHDRAWN."
    )


class ReviewDecision(BaseModel):
    """The registrar's local adjudication of exactly one application version."""

    registration_application_id: str = Field(description="Application business ID adjudicated.")
    registration_application_version: int = Field(
        ge=1, description="Exact application version the decision binds to."
    )
    outcome: DecisionOutcome = Field(description="APPROVED, NEEDS_INFO or DENIED.")
    reason_codes: List[ReasonCode] = Field(
        default_factory=list, description="Deficiency codes; empty only for APPROVED."
    )
    decided_at: str = Field(description="UTC ISO 8601 timestamp taken from the registry clock.")


class RegistrationCertificateVersion(BaseModel):
    """One version of a produced registration certificate wire."""

    registration_certificate_id: str = Field(
        pattern=r"^CERT-\d{4}-\d{4}$",
        description="Registry-assigned certificate business ID (CERT-{year}-{4-digit sequence}).",
    )
    version: int = Field(ge=1, description="1 at first issuance, incremented per later version.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version, or null for version 1."
    )
    registration_application_id: str = Field(
        description="Application business ID this certificate was issued against."
    )
    registration_application_version: int = Field(
        ge=1, description="Exact application version evaluated; authorizes only that version."
    )
    registry_id: str = Field(description="Always REG-ASH, copied from the cited application version.")
    foal_id: str = Field(description="Registered animal identity, copied from the application version.")
    foal_name: str = Field(description="Registered name, copied from the application version.")
    sire_id: str = Field(description="Sire identity, copied from the application version.")
    dam_id: str = Field(description="Dam identity, copied from the application version.")
    registration_number: str = Field(
        pattern=r"^ASH-\d{4}-\d{6}$",
        description="Studbook number ASH-{birth year}-{6-digit sequence}, unique to the animal.",
    )
    issued_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/New_York calendar date of issuance (YYYY-MM-DD).",
    )
    status: CertificateStatus = Field(description="REGISTERED, CORRECTED or VOID (terminal).")
    void_reason: Optional[VoidReason] = Field(
        default=None, description="Registry-local retirement reason; never on the exported wire."
    )


class RegisteredAnimal(BaseModel):
    """A breeding animal admitted to the ASH studbook; eligibility and name reference."""

    animal_id: str = Field(description="Shared animal identity used as dam_id or sire_id.")
    registered_name: str = Field(description="Name granted in the ASH studbook.")
    sex: AnimalSex = Field(description="MARE or STALLION.")
    registration_number: str = Field(
        pattern=r"^ASH-\d{4}-\d{6}$", description="ASH studbook number of the admitted animal."
    )
    admitted_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/New_York calendar date the animal was admitted.",
    )


class RegistryDatabase(BaseModel):
    """Complete registry state."""

    registry_id: str = Field(default=REGISTRY_ID, description="Registry identity code.")
    registry_name: str = Field(
        default="American Sport Horse Registry", description="Registry display name."
    )
    registry_location: str = Field(
        default="Bluegrass Region, Lexington, Fayette County, Kentucky, United States",
        description="Registry location.",
    )
    time_zone: str = Field(
        default="America/New_York", description="IANA zone used for every registry calendar date."
    )
    currency: str = Field(default="USD", description="Reporting currency.")
    foal_registration_fee: float = Field(
        default=FOAL_REGISTRATION_FEE, description="Registry-local minimum foal registration fee (USD)."
    )
    current_time: str = Field(
        default=DEFAULT_CURRENT_TIME, description="Registry clock, ISO 8601 UTC."
    )
    applications: Dict[str, RegistrationApplicationVersion] = Field(
        default_factory=dict,
        description="Received application versions keyed by '<registration_application_id>#<version>'.",
    )
    decisions: Dict[str, ReviewDecision] = Field(
        default_factory=dict,
        description="Local review decisions keyed by '<registration_application_id>#<version>'.",
    )
    certificates: Dict[str, RegistrationCertificateVersion] = Field(
        default_factory=dict,
        description="Certificate versions keyed by '<registration_certificate_id>#<version>'.",
    )
    registered_animals: Dict[str, RegisteredAnimal] = Field(
        default_factory=_default_registered_animals,
        description="ASH studbook reference rows keyed by animal_id.",
    )
    retired_registration_numbers: List[str] = Field(
        default_factory=list,
        description="Studbook numbers permanently retired by a VOID or CORRECTED certificate.",
    )
    certificate_seq: Dict[str, int] = Field(
        default_factory=dict,
        description="Last issued CERT-{year}-{sequence} value per issue year.",
    )
    registration_number_seq: Dict[str, int] = Field(
        default_factory=dict,
        description="Last issued ASH-{year}-{sequence} value per birth year.",
    )


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/registered_animals",
    ],
    "advance": [
        "/applications",
        "/certificates",
    ],
    "protected": [
        "/registry_id",
        "/applications/*/registration_application_id",
        "/applications/*/version",
        "/certificates/*/registration_certificate_id",
        "/certificates/*/foal_id",
        "/certificates/*/registration_number",
    ],
    "collections": {
        "/registered_animals": {"key": "animal_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject author edits that break registry domain invariants (pure; never mutates)."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("validate_authoring expects state dictionaries")
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")

    # Received wires and decisions are committed history: never edited or removed.
    for collection in ("applications", "certificates", "decisions"):
        prior = before.get(collection) or {}
        current = after.get(collection) or {}
        for key, row in prior.items():
            if current.get(key) != row:
                raise ValueError(
                    f"{collection}[{key}] is committed history and cannot be modified or removed"
                )

    animals = after.get("registered_animals") or {}
    names: Dict[str, str] = {}
    numbers: Dict[str, str] = {}
    for key, row in animals.items():
        animal_id = row.get("animal_id")
        if animal_id != key:
            raise ValueError(
                f"registered_animals[{key}] must store the row under its animal_id "
                f"(got {animal_id!r})"
            )
        normalized = _normalize_name(row.get("registered_name") or "")
        if not normalized:
            raise ValueError(f"registered_animals[{key}].registered_name is required")
        if normalized in names and names[normalized] != key:
            raise ValueError(
                f"registered_animals[{key}].registered_name {row.get('registered_name')!r} is "
                f"already granted to {names[normalized]!r}; supply an unused ASH name"
            )
        names[normalized] = key
        number = row.get("registration_number")
        if number in numbers and numbers[number] != key:
            raise ValueError(
                f"registered_animals[{key}].registration_number {number!r} is already held by "
                f"{numbers[number]!r}; supply a fresh ASH-<year>-<sequence> number"
            )
        numbers[number] = key
        if _parse_date(row.get("admitted_date")) is None:
            raise ValueError(
                f"registered_animals[{key}].admitted_date must be a YYYY-MM-DD calendar date"
            )

    if mode != "advance":
        return

    before_apps = before.get("applications") or {}
    after_apps = after.get("applications") or {}
    new_by_application: Dict[str, List[dict]] = {}
    for key, row in after_apps.items():
        if key in before_apps:
            continue
        app_id = row.get("registration_application_id")
        version = row.get("version")
        if key != _application_key(app_id, version):
            raise ValueError(
                f"applications[{key}] must be stored under '{app_id}#{version}'"
            )
        new_by_application.setdefault(app_id, []).append(row)

    for app_id, rows in new_by_application.items():
        held = sorted(
            r.get("version")
            for r in before_apps.values()
            if r.get("registration_application_id") == app_id
        )
        highest = held[-1] if held else 0
        if held:
            current_row = next(
                r
                for r in before_apps.values()
                if r.get("registration_application_id") == app_id
                and r.get("version") == highest
            )
            if current_row.get("status") == "WITHDRAWN":
                raise ValueError(
                    f"applications[{app_id}] is WITHDRAWN at version {highest} and is terminal; "
                    f"author later versions under a new registration_application_id"
                )
        for row in sorted(rows, key=lambda r: r.get("version") or 0):
            version = row.get("version")
            expected_version = highest + 1
            expected_predecessor = highest if highest else None
            if version != expected_version or row.get("predecessor_version") != expected_predecessor:
                raise ValueError(
                    f"applications[{app_id}] version {version} is out of sequence: the next "
                    f"accepted version is {expected_version} with predecessor_version "
                    f"{expected_predecessor}"
                )
            highest = version

    before_certs = before.get("certificates") or {}
    after_certs = after.get("certificates") or {}
    for key, row in after_certs.items():
        if key in before_certs:
            continue
        cert_id = row.get("registration_certificate_id")
        version = row.get("version")
        if key != _certificate_key(cert_id, version):
            raise ValueError(f"certificates[{key}] must be stored under '{cert_id}#{version}'")
        siblings = [
            r for r in after_certs.values()
            if r.get("registration_certificate_id") == cert_id and r.get("version") != version
        ]
        expected_version = (max(r.get("version") for r in siblings) + 1) if siblings else 1
        if version != expected_version:
            raise ValueError(
                f"certificate {cert_id} version {version} is out of sequence: the next accepted "
                f"version is {expected_version}"
            )
        if any(r.get("status") == "VOID" for r in siblings):
            raise ValueError(
                f"certificate {cert_id} already has a VOID version and is terminal; a reissue "
                f"needs a new registration_certificate_id"
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class AmericanSportHorseRegistry:
    """Registrar console of the American Sport Horse Registry."""

    def __init__(self, config: dict) -> None:
        self.config = RegistryDatabase(**config)

    # ---------------------------------------------------------------- helpers

    def _error(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"success": False, "error": error}

    def _registry_date(self) -> date:
        local = _local_date(self.config.current_time, self.config.time_zone)
        if local is None:
            local = _local_date(DEFAULT_CURRENT_TIME, self.config.time_zone) or date(2026, 3, 2)
        return local

    def _now_stamp(self) -> str:
        return _utc_stamp(self.config.current_time)

    def _application_rows(self, app_id: str) -> List[RegistrationApplicationVersion]:
        rows = [
            row
            for row in self.config.applications.values()
            if row.registration_application_id == app_id
        ]
        return sorted(rows, key=lambda row: row.version)

    def _application_ids(self) -> List[str]:
        return sorted({row.registration_application_id for row in self.config.applications.values()})

    def _certificate_rows(self, cert_id: str) -> List[RegistrationCertificateVersion]:
        rows = [
            row
            for row in self.config.certificates.values()
            if row.registration_certificate_id == cert_id
        ]
        return sorted(rows, key=lambda row: row.version)

    def _certificate_ids(self) -> List[str]:
        return sorted(
            {row.registration_certificate_id for row in self.config.certificates.values()}
        )

    def _live_certificates(self) -> List[RegistrationCertificateVersion]:
        live: List[RegistrationCertificateVersion] = []
        for cert_id in self._certificate_ids():
            current = self._certificate_rows(cert_id)[-1]
            if current.status != "VOID":
                live.append(current)
        return live

    def _live_certificate_for_foal(self, foal_id: str) -> Optional[RegistrationCertificateVersion]:
        for certificate in self._live_certificates():
            if certificate.foal_id == foal_id:
                return certificate
        return None

    def _name_holders(self) -> Dict[str, List[str]]:
        holders: Dict[str, List[str]] = {}
        for animal in self.config.registered_animals.values():
            key = _normalize_name(animal.registered_name)
            bucket = holders.setdefault(key, [])
            if animal.animal_id not in bucket:
                bucket.append(animal.animal_id)
        for certificate in self._live_certificates():
            key = _normalize_name(certificate.foal_name)
            bucket = holders.setdefault(key, [])
            if certificate.foal_id not in bucket:
                bucket.append(certificate.foal_id)
        return holders

    def _wire_application(self, row: RegistrationApplicationVersion) -> dict:
        return {
            "registration_application_id": row.registration_application_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "registry_id": row.registry_id,
            "farm_id": row.farm_id,
            "foal_id": row.foal_id,
            "foal_name": row.foal_name,
            "sire_id": row.sire_id,
            "dam_id": row.dam_id,
            "birth_date": row.birth_date,
            "breeding_method": row.breeding_method,
            "embryo_report_id": row.embryo_report_id,
            "embryo_report_version": row.embryo_report_version,
            "fee_amount": row.fee_amount,
            "currency": row.currency,
            "status": row.status,
        }

    def _wire_certificate(self, row: RegistrationCertificateVersion) -> dict:
        return {
            "registration_certificate_id": row.registration_certificate_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "registration_application_id": row.registration_application_id,
            "registration_application_version": row.registration_application_version,
            "registry_id": row.registry_id,
            "foal_id": row.foal_id,
            "foal_name": row.foal_name,
            "sire_id": row.sire_id,
            "dam_id": row.dam_id,
            "registration_number": row.registration_number,
            "issued_date": row.issued_date,
            "status": row.status,
        }

    def _evaluate_eligibility(self, row: RegistrationApplicationVersion) -> dict:
        rows = self._application_rows(row.registration_application_id)
        current_version = rows[-1].version if rows else row.version
        registry_date = self._registry_date()
        birth = _parse_date(row.birth_date)

        checks: Dict[str, bool] = {}
        checks["version_is_current"] = row.version == current_version
        checks["application_open"] = row.status != "WITHDRAWN"
        checks["registry_id_matches"] = row.registry_id == self.config.registry_id

        dam = self.config.registered_animals.get(row.dam_id)
        dam_ok = False
        if dam is not None and dam.sex == "MARE" and birth is not None:
            admitted = _parse_date(dam.admitted_date)
            dam_ok = admitted is not None and admitted.year <= birth.year
        checks["dam_admitted"] = dam_ok

        sire = self.config.registered_animals.get(row.sire_id)
        sire_ok = False
        if sire is not None and sire.sex == "STALLION" and birth is not None:
            admitted = _parse_date(sire.admitted_date)
            sire_ok = admitted is not None and admitted.year <= birth.year
        checks["sire_admitted"] = sire_ok

        checks["foal_born"] = birth is not None and birth <= registry_date

        format_ok = _name_format_ok(row.foal_name)
        holders = self._name_holders().get(_normalize_name(row.foal_name), [])
        unique_ok = all(holder == row.foal_id for holder in holders)
        checks["name_acceptable"] = format_ok and unique_ok

        checks["embryo_reference_paired"] = (row.embryo_report_id is None) == (
            row.embryo_report_version is None
        )
        checks["fee_acceptable"] = (
            row.currency == "USD" and row.fee_amount >= self.config.foal_registration_fee
        )
        checks["foal_not_registered"] = self._live_certificate_for_foal(row.foal_id) is None

        deficiencies: List[str] = []
        if not checks["registry_id_matches"]:
            deficiencies.append("REGISTRY_MISMATCH")
        if not checks["dam_admitted"]:
            deficiencies.append("DAM_NOT_IN_STUDBOOK")
        if not checks["sire_admitted"]:
            deficiencies.append("SIRE_NOT_IN_STUDBOOK")
        if not checks["foal_born"]:
            deficiencies.append("FOAL_NOT_YET_BORN")
        if not unique_ok:
            deficiencies.append("NAME_IN_USE")
        if not format_ok:
            deficiencies.append("NAME_INVALID_FORMAT")
        if not checks["embryo_reference_paired"]:
            deficiencies.append("EMBRYO_REFERENCE_INCOMPLETE")
        if not checks["fee_acceptable"]:
            deficiencies.append("FEE_AMOUNT_MISMATCH")
        if not checks["foal_not_registered"]:
            deficiencies.append("DUPLICATE_REGISTRATION")
        if not checks["application_open"]:
            deficiencies.append("APPLICATION_WITHDRAWN")
        if not checks["version_is_current"]:
            deficiencies.append("APPLICATION_VERSION_NOT_CURRENT")

        return {
            "registration_application_id": row.registration_application_id,
            "registration_application_version": row.version,
            "current": checks["version_is_current"],
            "registry_date": registry_date.isoformat(),
            "checks": checks,
            "deficiencies": deficiencies,
            "eligible": not deficiencies,
        }

    def _next_certificate_id(self, year: int) -> Tuple[str, int]:
        taken = {
            row.registration_certificate_id for row in self.config.certificates.values()
        }
        counter = self.config.certificate_seq.get(str(year), 0)
        while True:
            counter += 1
            candidate = f"CERT-{year}-{counter:04d}"
            if candidate not in taken:
                return candidate, counter

    def _next_registration_number(self, year: int) -> Tuple[str, int]:
        taken = set(self.config.retired_registration_numbers)
        taken.update(row.registration_number for row in self.config.certificates.values())
        taken.update(animal.registration_number for animal in self.config.registered_animals.values())
        counter = self.config.registration_number_seq.get(str(year), 0)
        while True:
            counter += 1
            candidate = f"ASH-{year}-{counter:06d}"
            if candidate not in taken:
                return candidate, counter

    def _registration_number_holders(self) -> Dict[str, List[str]]:
        holders: Dict[str, List[str]] = {}
        for animal in self.config.registered_animals.values():
            bucket = holders.setdefault(animal.registration_number, [])
            if animal.animal_id not in bucket:
                bucket.append(animal.animal_id)
        for row in self.config.certificates.values():
            bucket = holders.setdefault(row.registration_number, [])
            if row.foal_id not in bucket:
                bucket.append(row.foal_id)
        return holders

    # ------------------------------------------------------------------ tools

    @tool
    def import_registration_application(
        self,
        registration_application_id: str,
        version: int,
        predecessor_version: Optional[int],
        registry_id: str,
        farm_id: str,
        foal_id: str,
        foal_name: str,
        sire_id: str,
        dam_id: str,
        birth_date: str,
        breeding_method: Literal["AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER"],
        embryo_report_id: Optional[str],
        embryo_report_version: Optional[int],
        fee_amount: float,
        currency: Literal["USD"],
        status: Literal["SUBMITTED", "NEEDS_INFO", "APPROVED", "DENIED", "WITHDRAWN"],
    ) -> dict:
        """Receive one versioned foal registration application wire from Bluegrass Broodmare Farm.

        Every received version is stored verbatim and never edited. A business ID's first
        version must be version 1 with a null predecessor_version; later versions must be the
        held highest version plus one and cite that highest version as predecessor_version. A
        business ID whose current version is WITHDRAWN accepts no later version. Registering
        and eligibility are not decided here; a SUBMITTED status grants no registry authority.

        Args:
            registration_application_id: Stable producer business ID, e.g. REG-2027-0007.
            version: Version being delivered; 1 for the first, otherwise highest held plus 1.
            predecessor_version: Immediately prior version of the same ID, or null for version 1.
            registry_id: Registry addressed; REG-ASH is the only value that passes review.
            farm_id: Applicant farm ID, e.g. FRM-001.
            foal_id: Animal identity of the foal to be registered.
            foal_name: Requested registered name; uniqueness and format are checked at review.
            sire_id: Stallion identity, e.g. STL-2026-0021.
            dam_id: Mare identity, e.g. MARE-2026-0147.
            birth_date: America/New_York calendar date of birth, YYYY-MM-DD.
            breeding_method: AI_FRESH_COOLED, AI_FROZEN or LIVE_COVER.
            embryo_report_id: Declared lab embryo report ID, or null when none is declared.
            embryo_report_version: Declared embryo report version, or null when no report is declared.
            fee_amount: Applicant-declared USD fee decimal, retained exactly as received.
            currency: Currency code; USD is the only accepted value.
            status: SUBMITTED, NEEDS_INFO, APPROVED, DENIED or WITHDRAWN; WITHDRAWN is terminal.

        Returns:
            The stored wire object with its 16 wire keys (including registration_application_id
            and version), or an error envelope naming the offending field.
        """
        if not isinstance(registration_application_id, str):
            return self._error(
                "VALIDATION_ERROR", "registration_application_id must be a string.",
                "registration_application_id",
            )
        if not _is_int(version) or version < 1:
            return self._error("VALIDATION_ERROR", "version must be an integer of at least 1.", "version")
        if predecessor_version is not None:
            if not _is_int(predecessor_version) or predecessor_version < 1:
                return self._error(
                    "VALIDATION_ERROR",
                    "predecessor_version must be null or an integer of at least 1.",
                    "predecessor_version",
                )
        for name, value in (
            ("registry_id", registry_id),
            ("farm_id", farm_id),
            ("foal_id", foal_id),
            ("foal_name", foal_name),
            ("sire_id", sire_id),
            ("dam_id", dam_id),
        ):
            if not isinstance(value, str):
                return self._error("VALIDATION_ERROR", f"{name} must be a string.", name)
        if _parse_date(birth_date) is None:
            return self._error(
                "VALIDATION_ERROR", "birth_date must be a real YYYY-MM-DD calendar date.", "birth_date"
            )
        if not isinstance(breeding_method, str) or breeding_method not in BREEDING_METHODS:
            return self._error(
                "VALIDATION_ERROR",
                "breeding_method must be one of AI_FRESH_COOLED, AI_FROZEN, LIVE_COVER.",
                "breeding_method",
            )
        if embryo_report_id is not None and not isinstance(embryo_report_id, str):
            return self._error(
                "VALIDATION_ERROR", "embryo_report_id must be a string or null.",
                "embryo_report_id",
            )
        if embryo_report_version is not None:
            if not _is_int(embryo_report_version) or embryo_report_version < 1:
                return self._error(
                    "VALIDATION_ERROR",
                    "embryo_report_version must be null or an integer of at least 1.",
                    "embryo_report_version",
                )
        if not _is_number(fee_amount) or not math.isfinite(float(fee_amount)):
            return self._error(
                "VALIDATION_ERROR", "fee_amount must be a finite USD decimal number.", "fee_amount"
            )
        if not isinstance(currency, str) or currency != "USD":
            return self._error("VALIDATION_ERROR", "currency must be USD.", "currency")
        if not isinstance(status, str) or status not in APPLICATION_STATUSES:
            return self._error(
                "VALIDATION_ERROR",
                "status must be one of SUBMITTED, NEEDS_INFO, APPROVED, DENIED, WITHDRAWN.",
                "status",
            )

        candidate = RegistrationApplicationVersion(
            registration_application_id=registration_application_id,
            version=version,
            predecessor_version=predecessor_version,
            registry_id=registry_id,
            farm_id=farm_id,
            foal_id=foal_id,
            foal_name=foal_name,
            sire_id=sire_id,
            dam_id=dam_id,
            birth_date=birth_date,
            breeding_method=breeding_method,
            embryo_report_id=embryo_report_id,
            embryo_report_version=embryo_report_version,
            fee_amount=float(fee_amount),
            currency=currency,
            status=status,
        )

        key = _application_key(registration_application_id, version)
        held_row = self.config.applications.get(key)
        if held_row is not None:
            if held_row == candidate:
                return self._error(
                    "DUPLICATE_APPLICATION_VERSION",
                    f"Version {version} of {registration_application_id} is already held with "
                    f"identical values.",
                    "version",
                )
            return self._error(
                "VERSION_CONFLICT",
                f"Version {version} of {registration_application_id} is already held with "
                f"different values; deliver a later version instead of rewriting a held one.",
                "version",
            )

        rows = self._application_rows(registration_application_id)
        if rows:
            current = rows[-1]
            if current.status == "WITHDRAWN":
                return self._error(
                    "WITHDRAWN_TERMINAL",
                    f"Application {registration_application_id} is WITHDRAWN at version "
                    f"{current.version} and is terminal; open a new registration_application_id.",
                    "registration_application_id",
                )
            if version != current.version + 1 or predecessor_version != current.version:
                return self._error(
                    "VERSION_LINKAGE_INVALID",
                    f"Application {registration_application_id} is held up to version "
                    f"{current.version}; the next accepted version is {current.version + 1} with "
                    f"predecessor_version {current.version}.",
                    "version",
                )
        else:
            if version != 1 or predecessor_version is not None:
                return self._error(
                    "VERSION_LINKAGE_INVALID",
                    f"Application {registration_application_id} is not held; the first version "
                    f"must be 1 with predecessor_version null.",
                    "version",
                )

        self.config.applications[key] = candidate
        return self._wire_application(candidate)

    @tool
    def get_registration_application(
        self,
        registration_application_id: str,
        version: Optional[int] = None,
    ) -> dict:
        """Read every held version of one application business ID with the local decisions.

        Args:
            registration_application_id: Business ID returned by import_registration_application
                or list_registration_applications.
            version: Optional single held version to narrow the returned versions list; omit to
                receive all held versions.

        Returns:
            registration_application_id, current_version (highest held), versions ascending with
            all 16 wire keys each, and decisions ascending with registration_application_version,
            outcome, reason_codes and decided_at.
        """
        if not isinstance(registration_application_id, str):
            return self._error(
                "VALIDATION_ERROR", "registration_application_id must be a string.",
                "registration_application_id",
            )
        rows = self._application_rows(registration_application_id)
        if not rows:
            return self._error(
                "APPLICATION_NOT_FOUND",
                f"No application is held for {registration_application_id}.",
                "registration_application_id",
            )
        if version is not None:
            if not _is_int(version):
                return self._error("VALIDATION_ERROR", "version must be an integer.", "version")
            selected = [row for row in rows if row.version == version]
            if not selected:
                return self._error(
                    "VERSION_NOT_FOUND",
                    f"Version {version} of {registration_application_id} is not held.",
                    "version",
                )
        else:
            selected = rows

        decisions = sorted(
            (
                decision
                for decision in self.config.decisions.values()
                if decision.registration_application_id == registration_application_id
            ),
            key=lambda decision: decision.registration_application_version,
        )
        return {
            "registration_application_id": registration_application_id,
            "current_version": rows[-1].version,
            "versions": [self._wire_application(row) for row in selected],
            "decisions": [
                {
                    "registration_application_version": decision.registration_application_version,
                    "outcome": decision.outcome,
                    "reason_codes": list(decision.reason_codes),
                    "decided_at": decision.decided_at,
                }
                for decision in decisions
            ],
        }

    @tool
    def list_registration_applications(
        self,
        status: Optional[
            Literal["SUBMITTED", "NEEDS_INFO", "APPROVED", "DENIED", "WITHDRAWN"]
        ] = None,
        foal_id: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List applications by current status or foal identity, newest current version only.

        Filters match the current (highest) version of each business ID. Results are sorted by
        registration_application_id ascending and paged.

        Args:
            status: Optional filter on the current version's wire status: SUBMITTED, NEEDS_INFO,
                APPROVED, DENIED or WITHDRAWN.
            foal_id: Optional exact foal identity filter.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            total (matching applications before paging), limit, offset and applications, each row
            being the complete current-version wire object with all 16 keys.
        """
        if status is not None:
            if not isinstance(status, str) or status not in APPLICATION_STATUSES:
                return self._error(
                    "VALIDATION_ERROR",
                    "status must be one of SUBMITTED, NEEDS_INFO, APPROVED, DENIED, WITHDRAWN.",
                    "status",
                )
        if foal_id is not None and not isinstance(foal_id, str):
            return self._error("VALIDATION_ERROR", "foal_id must be a string.", "foal_id")
        if limit is None:
            limit = 20
        if offset is None:
            offset = 0
        if not _is_int(limit) or not (1 <= limit <= 100):
            return self._error(
                "VALIDATION_ERROR", "limit must be an integer between 1 and 100.", "limit"
            )
        if not _is_int(offset) or offset < 0:
            return self._error(
                "VALIDATION_ERROR", "offset must be an integer of at least 0.", "offset"
            )

        rows: List[RegistrationApplicationVersion] = []
        for app_id in self._application_ids():
            current = self._application_rows(app_id)[-1]
            if status is not None and current.status != status:
                continue
            if foal_id is not None and current.foal_id != foal_id:
                continue
            rows.append(current)

        page = rows[offset: offset + limit]
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "applications": [self._wire_application(row) for row in page],
        }

    @tool
    def check_registration_eligibility(
        self,
        registration_application_id: str,
        version: int,
    ) -> dict:
        """Evaluate one held application version against the registry clock and its own studbook.

        Read-only preview: it persists nothing and is recomputed on every call, so advancing the
        registry clock re-evaluates a not-yet-born foal. Only an empty deficiencies list makes the
        version eligible for an APPROVED decision and certificate issuance.

        Args:
            registration_application_id: Application business ID to evaluate.
            version: Exact held version to evaluate; decisions and certificates cite this version.

        Returns:
            registration_application_id, registration_application_version, current,
            registry_date (America/New_York today), checks (booleans keyed by version_is_current,
            application_open, registry_id_matches, dam_admitted, sire_admitted, foal_born,
            name_acceptable, embryo_reference_paired, fee_acceptable, foal_not_registered),
            deficiencies (reason codes) and eligible.
        """
        if not isinstance(registration_application_id, str):
            return self._error(
                "VALIDATION_ERROR", "registration_application_id must be a string.",
                "registration_application_id",
            )
        if not _is_int(version):
            return self._error("VALIDATION_ERROR", "version must be an integer.", "version")
        rows = self._application_rows(registration_application_id)
        if not rows:
            return self._error(
                "APPLICATION_NOT_FOUND",
                f"No application is held for {registration_application_id}.",
                "registration_application_id",
            )
        row = next((item for item in rows if item.version == version), None)
        if row is None:
            return self._error(
                "VERSION_NOT_FOUND",
                f"Version {version} of {registration_application_id} is not held.",
                "version",
            )
        return self._evaluate_eligibility(row)

    @tool
    def record_registration_decision(
        self,
        registration_application_id: str,
        registration_application_version: int,
        outcome: Literal["APPROVED", "NEEDS_INFO", "DENIED"],
        reason_codes: Optional[List[str]] = None,
    ) -> dict:
        """Record the registrar's binding decision on the current version of an application.

        Only APPROVED unlocks certificate export for that exact version and requires an empty
        reason list; NEEDS_INFO and DENIED require at least one code. A withdrawn version, a
        version that is not the highest held, or a version already cited by a live certificate
        cannot be decided.

        Args:
            registration_application_id: Application business ID being adjudicated.
            registration_application_version: Exact version to bind; must be the highest held.
            outcome: APPROVED, NEEDS_INFO or DENIED.
            reason_codes: Deficiency codes from the registry's closed list; at least one for
                NEEDS_INFO or DENIED, empty or omitted for APPROVED.

        Returns:
            The stored decision with registration_application_id, registration_application_version,
            outcome, reason_codes and decided_at (UTC ISO 8601).
        """
        if not isinstance(registration_application_id, str):
            return self._error(
                "VALIDATION_ERROR", "registration_application_id must be a string.",
                "registration_application_id",
            )
        if not _is_int(registration_application_version) or registration_application_version < 1:
            return self._error(
                "VALIDATION_ERROR",
                "registration_application_version must be an integer of at least 1.",
                "registration_application_version",
            )
        if not isinstance(outcome, str) or outcome not in DECISION_OUTCOMES:
            return self._error(
                "VALIDATION_ERROR", "outcome must be APPROVED, NEEDS_INFO or DENIED.", "outcome"
            )
        codes: List[str] = []
        if reason_codes is not None:
            if not isinstance(reason_codes, list):
                return self._error(
                    "VALIDATION_ERROR", "reason_codes must be a list of reason codes.",
                    "reason_codes",
                )
            for code in reason_codes:
                if not isinstance(code, str) or code not in REASON_CODES:
                    return self._error(
                        "INVALID_REASON_CODES",
                        f"reason code {code!r} is not in the registry's closed list: "
                        f"{', '.join(REASON_CODES)}.",
                        "reason_codes",
                    )
                if code not in codes:
                    codes.append(code)

        rows = self._application_rows(registration_application_id)
        if not rows:
            return self._error(
                "APPLICATION_NOT_FOUND",
                f"No application is held for {registration_application_id}.",
                "registration_application_id",
            )
        row = next(
            (item for item in rows if item.version == registration_application_version), None
        )
        if row is None:
            return self._error(
                "VERSION_NOT_FOUND",
                f"Version {registration_application_version} of {registration_application_id} "
                f"is not held.",
                "registration_application_version",
            )
        if rows[-1].version != registration_application_version:
            return self._error(
                "APPLICATION_VERSION_NOT_CURRENT",
                f"Version {registration_application_version} of {registration_application_id} is "
                f"not current; version {rows[-1].version} is held, and a decision binds only to "
                f"the current version.",
                "registration_application_version",
            )
        if row.status == "WITHDRAWN":
            return self._error(
                "APPLICATION_WITHDRAWN",
                f"Version {row.version} of {registration_application_id} was WITHDRAWN by the "
                f"applicant; no decision or certificate may be recorded for it.",
                "registration_application_id",
            )
        if outcome == "APPROVED":
            if codes:
                return self._error(
                    "INVALID_REASON_CODES",
                    "An APPROVED decision carries an empty reason_codes list.",
                    "reason_codes",
                )
        elif not codes:
            return self._error(
                "INVALID_REASON_CODES",
                f"A {outcome} decision requires at least one reason code.",
                "reason_codes",
            )

        for certificate in self._live_certificates():
            if (
                certificate.registration_application_id == registration_application_id
                and certificate.registration_application_version
                == registration_application_version
            ):
                return self._error(
                    "DECISION_LOCKED",
                    f"Live certificate {certificate.registration_certificate_id} cites version "
                    f"{registration_application_version} of {registration_application_id}; its "
                    f"decision can no longer be replaced.",
                    "registration_application_version",
                )

        if outcome == "APPROVED":
            evaluation = self._evaluate_eligibility(row)
            if evaluation["deficiencies"]:
                return self._error(
                    "INELIGIBLE_APPLICATION",
                    f"Application version {registration_application_version} of "
                    f"{registration_application_id} cannot be approved: "
                    f"{', '.join(evaluation['deficiencies'])}.",
                    "outcome",
                )

        decision = ReviewDecision(
            registration_application_id=registration_application_id,
            registration_application_version=registration_application_version,
            outcome=outcome,
            reason_codes=codes,
            decided_at=self._now_stamp(),
        )
        self.config.decisions[
            _application_key(registration_application_id, registration_application_version)
        ] = decision
        return {
            "registration_application_id": decision.registration_application_id,
            "registration_application_version": decision.registration_application_version,
            "outcome": decision.outcome,
            "reason_codes": list(decision.reason_codes),
            "decided_at": decision.decided_at,
        }

    @tool
    def export_registration_certificate(
        self,
        status: Literal["REGISTERED", "CORRECTED", "VOID"],
        registration_application_id: Optional[str] = None,
        registration_application_version: Optional[int] = None,
        registration_certificate_id: Optional[str] = None,
        issued_date: Optional[str] = None,
        registration_number: Optional[str] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Export a versioned registration certificate wire to Bluegrass Broodmare Farm.

        REGISTERED issues version 1 for an APPROVED, current application version with no live
        certificate for the foal, allocating the certificate ID and studbook number. CORRECTED
        adds a version of the same certificate ID for a new issued_date and/or registration_number
        while keeping the cited application version, the animal identity and the registered name.
        VOID retires the certificate ID terminally. Any refusal leaves state unchanged.

        Args:
            status: REGISTERED, CORRECTED or VOID.
            registration_application_id: Application business ID; required for REGISTERED only.
            registration_application_version: Exact application version to certify; required for
                REGISTERED only.
            registration_certificate_id: Certificate business ID; required for CORRECTED and VOID.
            issued_date: America/New_York issuance date YYYY-MM-DD; required for REGISTERED,
                optional new value for CORRECTED, omitted for VOID. Must lie between the cited
                birth_date and the registry's current America/New_York date.
            registration_number: Corrected studbook number ASH-nnnn-nnnnnn for CORRECTED only;
                must not be retired or held by another animal or another live certificate.
            void_reason: WRONG_ANIMAL_IDENTITY, WRONG_PARENTAGE, AUTHORIZING_VERSION_SUPERSEDED,
                DUPLICATE_REGISTRATION or ISSUED_IN_ERROR; required for VOID only.

        Returns:
            The exported 13-key certificate wire object (registration_certificate_id, version,
            predecessor_version, registration_application_id, registration_application_version,
            registry_id, foal_id, foal_name, sire_id, dam_id, registration_number, issued_date,
            status), or an error envelope.
        """
        if not isinstance(status, str) or status not in CERTIFICATE_STATUSES:
            return self._error(
                "VALIDATION_ERROR", "status must be REGISTERED, CORRECTED or VOID.", "status"
            )

        if status == "REGISTERED":
            if (
                registration_certificate_id is not None
                or registration_number is not None
                or void_reason is not None
            ):
                return self._error(
                    "INVALID_STATUS_TRANSITION",
                    "REGISTERED allocates its own registration_certificate_id and "
                    "registration_number; registration_certificate_id, registration_number and "
                    "void_reason must be omitted.",
                    "status",
                )
            if (
                registration_application_id is None
                or registration_application_version is None
                or issued_date is None
            ):
                return self._error(
                    "INVALID_STATUS_TRANSITION",
                    "REGISTERED requires registration_application_id, "
                    "registration_application_version and issued_date.",
                    "status",
                )
            if not isinstance(registration_application_id, str):
                return self._error(
                    "VALIDATION_ERROR", "registration_application_id must be a string.",
                    "registration_application_id",
                )
            if (
                not _is_int(registration_application_version)
                or registration_application_version < 1
            ):
                return self._error(
                    "VALIDATION_ERROR",
                    "registration_application_version must be an integer of at least 1.",
                    "registration_application_version",
                )
            rows = self._application_rows(registration_application_id)
            if not rows:
                return self._error(
                    "APPLICATION_NOT_FOUND",
                    f"No application is held for {registration_application_id}.",
                    "registration_application_id",
                )
            row = next(
                (item for item in rows if item.version == registration_application_version), None
            )
            if row is None:
                return self._error(
                    "VERSION_NOT_FOUND",
                    f"Version {registration_application_version} of {registration_application_id} "
                    f"is not held.",
                    "registration_application_version",
                )
            if rows[-1].version != registration_application_version:
                return self._error(
                    "APPLICATION_VERSION_NOT_CURRENT",
                    f"Version {registration_application_version} of {registration_application_id} "
                    f"is not current; version {rows[-1].version} is held.",
                    "registration_application_version",
                )
            if row.status == "WITHDRAWN":
                return self._error(
                    "APPLICATION_WITHDRAWN",
                    f"Version {row.version} of {registration_application_id} was WITHDRAWN; no "
                    f"certificate may be issued against it.",
                    "registration_application_id",
                )
            live = self._live_certificate_for_foal(row.foal_id)
            if live is not None:
                return self._error(
                    "DUPLICATE_REGISTRATION",
                    f"Foal {row.foal_id} already holds certificate "
                    f"{live.registration_certificate_id}; export a VOID version of it before "
                    f"registering again.",
                    "registration_application_id",
                )
            decision = self.config.decisions.get(
                _application_key(registration_application_id, registration_application_version)
            )
            if decision is None or decision.outcome != "APPROVED":
                return self._error(
                    "APPLICATION_NOT_APPROVED",
                    f"No APPROVED decision is recorded for version "
                    f"{registration_application_version} of {registration_application_id}; record "
                    f"an APPROVED decision before issuing a certificate.",
                    "registration_application_version",
                )
            evaluation = self._evaluate_eligibility(row)
            if evaluation["deficiencies"]:
                return self._error(
                    "INELIGIBLE_APPLICATION",
                    f"Application version {registration_application_version} of "
                    f"{registration_application_id} is no longer eligible at the registry date "
                    f"{evaluation['registry_date']}: "
                    f"{', '.join(evaluation['deficiencies'])}.",
                    "registration_application_version",
                )
            issued = _parse_date(issued_date)
            birth = _parse_date(row.birth_date)
            registry_date = self._registry_date()
            if issued is None:
                return self._error(
                    "INVALID_ISSUED_DATE",
                    "issued_date must be a real YYYY-MM-DD calendar date.",
                    "issued_date",
                )
            if birth is None or not (birth <= issued <= registry_date):
                return self._error(
                    "INVALID_ISSUED_DATE",
                    f"issued_date must lie between the cited birth_date {row.birth_date} and the "
                    f"registry date {registry_date.isoformat()}.",
                    "issued_date",
                )

            certificate_id, certificate_counter = self._next_certificate_id(issued.year)
            number, number_counter = self._next_registration_number(birth.year)
            certificate = RegistrationCertificateVersion(
                registration_certificate_id=certificate_id,
                version=1,
                predecessor_version=None,
                registration_application_id=row.registration_application_id,
                registration_application_version=row.version,
                registry_id=row.registry_id,
                foal_id=row.foal_id,
                foal_name=row.foal_name,
                sire_id=row.sire_id,
                dam_id=row.dam_id,
                registration_number=number,
                issued_date=issued_date,
                status="REGISTERED",
                void_reason=None,
            )
            self.config.certificate_seq[str(issued.year)] = certificate_counter
            self.config.registration_number_seq[str(birth.year)] = number_counter
            self.config.certificates[_certificate_key(certificate_id, 1)] = certificate
            return self._wire_certificate(certificate)

        if status == "CORRECTED":
            if (
                registration_application_id is not None
                or registration_application_version is not None
                or void_reason is not None
            ):
                return self._error(
                    "INVALID_STATUS_TRANSITION",
                    "CORRECTED carries the cited application version and animal identity over "
                    f"from the prior version; registration_application_id, "
                    f"registration_application_version and void_reason must be omitted.",
                    "status",
                )
            if registration_certificate_id is None:
                return self._error(
                    "INVALID_STATUS_TRANSITION",
                    "CORRECTED requires registration_certificate_id.",
                    "registration_certificate_id",
                )
            if not isinstance(registration_certificate_id, str):
                return self._error(
                    "VALIDATION_ERROR", "registration_certificate_id must be a string.",
                    "registration_certificate_id",
                )
            if issued_date is None and registration_number is None:
                return self._error(
                    "NO_CORRECTION_SUPPLIED",
                    "Supply a corrected issued_date or registration_number.",
                    "issued_date",
                )
            if issued_date is not None and not isinstance(issued_date, str):
                return self._error(
                    "VALIDATION_ERROR", "issued_date must be a YYYY-MM-DD string.", "issued_date"
                )
            if registration_number is not None and not isinstance(registration_number, str):
                return self._error(
                    "VALIDATION_ERROR", "registration_number must be a string.",
                    "registration_number",
                )
            rows = self._certificate_rows(registration_certificate_id)
            if not rows:
                return self._error(
                    "CERTIFICATE_NOT_FOUND",
                    f"No certificate is held for {registration_certificate_id}.",
                    "registration_certificate_id",
                )
            prior = rows[-1]
            if prior.status == "VOID":
                return self._error(
                    "CERTIFICATE_VOID",
                    f"Certificate {registration_certificate_id} is VOID at version {prior.version} "
                    f"and is terminal; a reissue needs a new registration_certificate_id.",
                    "registration_certificate_id",
                )
            application_rows = self._application_rows(prior.registration_application_id)
            if not application_rows or (
                application_rows[-1].version != prior.registration_application_version
            ):
                current_version = (
                    application_rows[-1].version if application_rows else "none held"
                )
                return self._error(
                    "AUTHORIZATION_SUPERSEDED",
                    f"Certificate {registration_certificate_id} cites version "
                    f"{prior.registration_application_version} of "
                    f"{prior.registration_application_id}, which is no longer current (current "
                    f"version {current_version}); export a VOID version and reissue against the "
                    f"approved current version.",
                    "registration_certificate_id",
                )
            cited = application_rows[-1]
            birth = _parse_date(cited.birth_date)
            registry_date = self._registry_date()
            new_issued_date = prior.issued_date if issued_date is None else issued_date
            issued = _parse_date(new_issued_date)
            if issued is None or birth is None or not (birth <= issued <= registry_date):
                return self._error(
                    "INVALID_ISSUED_DATE",
                    f"issued_date must lie between the cited birth_date {cited.birth_date} and the "
                    f"registry date {registry_date.isoformat()}.",
                    "issued_date",
                )
            new_number = prior.registration_number if registration_number is None else registration_number
            if not REGISTRATION_NUMBER_RE.match(new_number):
                return self._error(
                    "INVALID_REGISTRATION_NUMBER",
                    "registration_number must match ASH-nnnn-nnnnnn.",
                    "registration_number",
                )
            if new_number != prior.registration_number:
                if new_number in self.config.retired_registration_numbers:
                    return self._error(
                        "INVALID_REGISTRATION_NUMBER",
                        f"registration_number {new_number} is permanently retired and cannot be "
                        f"reused by any animal.",
                        "registration_number",
                    )
                holders = self._registration_number_holders()
                if any(
                    holder != prior.foal_id for holder in holders.get(new_number, [])
                ):
                    return self._error(
                        "INVALID_REGISTRATION_NUMBER",
                        f"registration_number {new_number} is already held by another animal or "
                        f"another live certificate.",
                        "registration_number",
                    )
            corrected = RegistrationCertificateVersion(
                registration_certificate_id=prior.registration_certificate_id,
                version=prior.version + 1,
                predecessor_version=prior.version,
                registration_application_id=prior.registration_application_id,
                registration_application_version=prior.registration_application_version,
                registry_id=prior.registry_id,
                foal_id=prior.foal_id,
                foal_name=prior.foal_name,
                sire_id=prior.sire_id,
                dam_id=prior.dam_id,
                registration_number=new_number,
                issued_date=new_issued_date,
                status="CORRECTED",
                void_reason=None,
            )
            if (
                new_number != prior.registration_number
                and prior.registration_number not in self.config.retired_registration_numbers
            ):
                self.config.retired_registration_numbers.append(prior.registration_number)
            self.config.certificates[
                _certificate_key(corrected.registration_certificate_id, corrected.version)
            ] = corrected
            return self._wire_certificate(corrected)

        # status == "VOID"
        if (
            issued_date is not None
            or registration_number is not None
            or registration_application_id is not None
            or registration_application_version is not None
        ):
            return self._error(
                "INVALID_STATUS_TRANSITION",
                "VOID carries the prior version over unchanged; issued_date, registration_number, "
                "registration_application_id and registration_application_version must be omitted.",
                "status",
            )
        if registration_certificate_id is None or void_reason is None:
            return self._error(
                "INVALID_STATUS_TRANSITION",
                "VOID requires registration_certificate_id and void_reason.",
                "void_reason",
            )
        if not isinstance(registration_certificate_id, str):
            return self._error(
                "VALIDATION_ERROR", "registration_certificate_id must be a string.",
                "registration_certificate_id",
            )
        if not isinstance(void_reason, str) or void_reason not in VOID_REASONS:
            return self._error(
                "VALIDATION_ERROR",
                "void_reason must be one of WRONG_ANIMAL_IDENTITY, WRONG_PARENTAGE, "
                "AUTHORIZING_VERSION_SUPERSEDED, DUPLICATE_REGISTRATION, ISSUED_IN_ERROR.",
                "void_reason",
            )
        rows = self._certificate_rows(registration_certificate_id)
        if not rows:
            return self._error(
                "CERTIFICATE_NOT_FOUND",
                f"No certificate is held for {registration_certificate_id}.",
                "registration_certificate_id",
            )
        prior = rows[-1]
        if prior.status == "VOID":
            return self._error(
                "CERTIFICATE_VOID",
                f"Certificate {registration_certificate_id} is already VOID at version "
                f"{prior.version} and is terminal.",
                "registration_certificate_id",
            )
        voided = RegistrationCertificateVersion(
            registration_certificate_id=prior.registration_certificate_id,
            version=prior.version + 1,
            predecessor_version=prior.version,
            registration_application_id=prior.registration_application_id,
            registration_application_version=prior.registration_application_version,
            registry_id=prior.registry_id,
            foal_id=prior.foal_id,
            foal_name=prior.foal_name,
            sire_id=prior.sire_id,
            dam_id=prior.dam_id,
            registration_number=prior.registration_number,
            issued_date=prior.issued_date,
            status="VOID",
            void_reason=void_reason,
        )
        if prior.registration_number not in self.config.retired_registration_numbers:
            self.config.retired_registration_numbers.append(prior.registration_number)
        self.config.certificates[
            _certificate_key(voided.registration_certificate_id, voided.version)
        ] = voided
        return self._wire_certificate(voided)

    @tool
    def get_registration_certificate(
        self,
        registration_certificate_id: Optional[str] = None,
        registration_application_id: Optional[str] = None,
        foal_id: Optional[str] = None,
    ) -> dict:
        """Read certificate history by certificate ID, application ID or foal ID.

        All supplied filters must match the certificate's current (highest) version. Unknown
        values return a successful empty list. Nothing is persisted.

        Args:
            registration_certificate_id: Certificate business ID, e.g. CERT-2027-0001.
            registration_application_id: Return certificates issued against this application ID.
            foal_id: Return certificates issued for this animal identity.

        Returns:
            certificates sorted by registration_certificate_id, each with
            registration_certificate_id, current_version, authorization_current (false once the
            cited application version is no longer current or the certificate is VOID) and
            versions ascending with the 13 wire keys plus the local void_reason.
        """
        if (
            registration_certificate_id is None
            and registration_application_id is None
            and foal_id is None
        ):
            return self._error(
                "MISSING_FILTER",
                "Supply registration_certificate_id, registration_application_id or foal_id.",
                "registration_certificate_id",
            )
        for name, value in (
            ("registration_certificate_id", registration_certificate_id),
            ("registration_application_id", registration_application_id),
            ("foal_id", foal_id),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("VALIDATION_ERROR", f"{name} must be a string.", name)

        output: List[dict] = []
        for cert_id in self._certificate_ids():
            rows = self._certificate_rows(cert_id)
            current = rows[-1]
            if registration_certificate_id is not None and cert_id != registration_certificate_id:
                continue
            if (
                registration_application_id is not None
                and current.registration_application_id != registration_application_id
            ):
                continue
            if foal_id is not None and current.foal_id != foal_id:
                continue
            application_rows = self._application_rows(current.registration_application_id)
            authorization_current = (
                current.status != "VOID"
                and bool(application_rows)
                and application_rows[-1].version == current.registration_application_version
            )
            versions = []
            for row in rows:
                wire = self._wire_certificate(row)
                wire["void_reason"] = row.void_reason
                versions.append(wire)
            output.append(
                {
                    "registration_certificate_id": cert_id,
                    "current_version": current.version,
                    "authorization_current": authorization_current,
                    "versions": versions,
                }
            )
        return {"certificates": output}

    @tool
    def list_registered_animals(
        self,
        search: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Search the ASH studbook of admitted breeding animals.

        Use it to confirm that a dam or sire was admitted by the foal's birth year, or to see
        registered names already in use before a name is granted.

        Args:
            search: Optional case-insensitive substring of animal_id or registered_name, e.g.
                MARE-2026-0147, STL-2026-0021 or Rosewood.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            total (matching animals before paging), limit, offset and animals sorted by animal_id,
            each with animal_id, registered_name, sex, registration_number and admitted_date.
        """
        if search is not None and not isinstance(search, str):
            return self._error("VALIDATION_ERROR", "search must be a string.", "search")
        if limit is None:
            limit = 20
        if offset is None:
            offset = 0
        if not _is_int(limit) or not (1 <= limit <= 100):
            return self._error(
                "VALIDATION_ERROR", "limit must be an integer between 1 and 100.", "limit"
            )
        if not _is_int(offset) or offset < 0:
            return self._error(
                "VALIDATION_ERROR", "offset must be an integer of at least 0.", "offset"
            )

        needle = search.casefold() if isinstance(search, str) else None
        rows: List[RegisteredAnimal] = []
        for animal_id in sorted(self.config.registered_animals):
            animal = self.config.registered_animals[animal_id]
            if needle is not None:
                if (
                    needle not in animal.animal_id.casefold()
                    and needle not in animal.registered_name.casefold()
                ):
                    continue
            rows.append(animal)

        page = rows[offset: offset + limit]
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "animals": [
                {
                    "animal_id": animal.animal_id,
                    "registered_name": animal.registered_name,
                    "sex": animal.sex,
                    "registration_number": animal.registration_number,
                    "admitted_date": animal.admitted_date,
                }
                for animal in page
            ],
        }


DATABASE_SCHEMA = [
    RegistrationApplicationVersion,
    ReviewDecision,
    RegistrationCertificateVersion,
    RegisteredAnimal,
    RegistryDatabase,
]

TOOL_CLASS = AmericanSportHorseRegistry
