"""WNC Rescue Partners rescue-intake console (BlueRidgeAnimalAlliance).

Receives Blue Ridge Animal Shelter's versioned transfer offers, records WNCRP's
ACCEPTED/DECLINED decisions with custody-effective times, exports versioned transfer
acceptances, and records local rescue custody after physical pickup at BRAS-MAIN.
"""

import math
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ------------------------------------------------------------------ code sets

SHELTER_PARTY_ID = "BRAS"
PICKUP_SITE = "BRAS-MAIN"
SPECIES_CODES = ("DOG", "CAT", "OTHER", "BAT")
SEX_CODES = ("MALE", "FEMALE", "UNKNOWN")
REASON_CODES = ("BEHAVIOR", "MEDICAL", "CAPACITY", "OTHER")
STATUS_CODES = ("ACTIVE", "VOID")
DECISION_CODES = ("ACCEPTED", "DECLINED")
OPENING_TIME = "2026-06-15T13:00:00+00:00"
DEFAULT_TIME_ZONE = "America/New_York"


# ------------------------------------------------------------------- refusals


class _Refusal(Exception):
    """Controlled refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def response(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


# ------------------------------------------------------- parsing and coercion


def _parse_utc(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_type",
            f"{field} must be an ISO 8601 UTC timestamp string such as 2026-06-16T14:00:00Z.",
            field,
        )
    text = value.strip()
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 timestamp such as 2026-06-16T14:00:00Z; received {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must carry a UTC offset because wire timestamps are ISO 8601 UTC; received {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _fmt_ts(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_local_date(value, field: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_date",
            f"{field} must be a calendar date (YYYY-MM-DD) in {DEFAULT_TIME_ZONE}.",
            field,
        )
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise _Refusal(
            "invalid_date",
            f"{field} must be a calendar date written as YYYY-MM-DD; received {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_date",
            f"{field} must be an existing calendar date written as YYYY-MM-DD; received {value!r}.",
            field,
        )


def _zone(name: str):
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:
        return None


def _dst_window(year: int):
    march_first = date(year, 3, 1)
    first_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7)
    start = first_sunday_march + timedelta(days=7)
    november_first = date(year, 11, 1)
    end = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    return start, end


def _local_to_utc(naive: datetime, zone_name: str) -> datetime:
    zone = _zone(zone_name)
    if zone is not None:
        return naive.replace(tzinfo=zone).astimezone(timezone.utc)
    start, end = _dst_window(naive.year)
    offset = -4 if start <= naive.date() < end else -5
    return naive.replace(tzinfo=timezone(timedelta(hours=offset))).astimezone(timezone.utc)


def _local_day_start(value, zone_name: str) -> datetime:
    parsed = _parse_local_date(value, "available_at")
    return _local_to_utc(datetime.combine(parsed, dtime(0, 0, 0)), zone_name)


def _local_day_end(value, zone_name: str, field: str = "expires_at") -> datetime:
    parsed = _parse_local_date(value, field)
    return _local_to_utc(datetime.combine(parsed, dtime(23, 59, 59)), zone_name)


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_type", f"{field} is required and must be a non-empty string.", field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_type", f"{field} must be an integer; received {value!r}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_value", f"{field} must be at least {minimum}; received {value}.", field)
    return value


def _req_number(value, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_type", f"{field} must be a number in decimal pounds; received {value!r}.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_value", f"{field} must be a finite number; received {value!r}.", field)
    if minimum is not None and number < minimum:
        raise _Refusal("invalid_value", f"{field} must be at least {minimum}; received {value!r}.", field)
    return number


def _req_choice(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_value",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field,
        )
    return value


def _version_key(business_id, version) -> str:
    return f"{business_id}@{version}"


def _offer_wire(record) -> dict:
    return {
        "transfer_offer_id": record.transfer_offer_id,
        "version": record.version,
        "animal_id": record.animal_id,
        "shelter_id": record.shelter_id,
        "species": record.species,
        "sex": record.sex,
        "breed": record.breed,
        "age_weeks": record.age_weeks,
        "weight_lb": record.weight_lb,
        "reason": record.reason,
        "available_at": record.available_at,
        "expires_at": record.expires_at,
        "status": record.status,
    }


def _acceptance_wire(record) -> dict:
    return {
        "transfer_acceptance_id": record.transfer_acceptance_id,
        "version": record.version,
        "transfer_offer_id": record.transfer_offer_id,
        "transfer_offer_version": record.transfer_offer_version,
        "animal_id": record.animal_id,
        "decision": record.decision,
        "custody_effective_at": record.custody_effective_at,
        "status": record.status,
    }


def _custody_wire(record) -> dict:
    return {
        "custody_record_id": record.custody_record_id,
        "animal_id": record.animal_id,
        "transfer_offer_id": record.transfer_offer_id,
        "transfer_offer_version": record.transfer_offer_version,
        "transfer_acceptance_id": record.transfer_acceptance_id,
        "transfer_acceptance_version": record.transfer_acceptance_version,
        "pickup_at": record.pickup_at,
        "pickup_site": record.pickup_site,
        "status": record.status,
    }


def _custody_sort_key(record) -> tuple:
    suffix = record.custody_record_id.rsplit("-", 1)[-1]
    number = int(suffix) if suffix.isdigit() else 0
    return (number, record.custody_record_id)


# --------------------------------------------------------------------- models


class ReceivedTransferOffer(BaseModel):
    """One verbatim BRAS transfer-offer wire version stored at WNCRP."""

    transfer_offer_id: str = Field(description="BRAS offer business ID such as TRO-2026-0009.")
    version: int = Field(ge=1, description="Integer starting at 1; the highest version under the ID is current.")
    animal_id: str = Field(description="Animal business identifier supplied by BRAS.")
    shelter_id: Literal["BRAS"] = Field(description="Producing shelter party ID; always BRAS.")
    species: Literal["DOG", "CAT", "OTHER", "BAT"] = Field(description="Species code from the shared code set.")
    sex: Literal["MALE", "FEMALE", "UNKNOWN"] = Field(description="Sex code from the shared code set.")
    breed: str = Field(description="Free-text uppercase breed label exactly as received.")
    age_weeks: int = Field(ge=0, description="Integer age in weeks.")
    weight_lb: float = Field(ge=0.0, description="Weight in decimal pounds, stored as received without rounding.")
    reason: Literal["BEHAVIOR", "MEDICAL", "CAPACITY", "OTHER"] = Field(description="Transfer reason code.")
    available_at: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Local Buncombe County date (America/New_York) when custody may begin at 00:00.",
    )
    expires_at: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Local Buncombe County date (America/New_York) when acceptance lapses at 23:59:59.",
    )
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE or VOID validity of this offer version.")


class TransferAcceptance(BaseModel):
    """One versioned WNCRP transfer decision emitted to BRAS."""

    transfer_acceptance_id: str = Field(description="WNCRP acceptance business ID such as TRA-2026-0001.")
    version: int = Field(ge=1, description="Integer starting at 1; the highest version under the ID is current.")
    transfer_offer_id: str = Field(description="Received offer business ID this decision names.")
    transfer_offer_version: int = Field(ge=1, description="Exact received offer version this decision authorizes.")
    animal_id: str = Field(description="Animal identifier derived from the named offer version.")
    decision: Literal["ACCEPTED", "DECLINED"] = Field(description="ACCEPTED or DECLINED decision code.")
    custody_effective_at: Optional[str] = Field(
        default=None,
        description="UTC timestamp when custody may pass; non-null only for an ACTIVE ACCEPTED version.",
    )
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE or VOID validity of this acceptance version.")


class RescueCustody(BaseModel):
    """Local (non-wire) record that WNCRP physically took rescue-side custody."""

    custody_record_id: str = Field(description="Local identifier such as CUS-2026-0001.")
    animal_id: str = Field(description="Animal taken into local rescue custody.")
    transfer_offer_id: str = Field(description="Offer business ID carried by the referenced acceptance.")
    transfer_offer_version: int = Field(ge=1, description="Exact offer version carried by the referenced acceptance.")
    transfer_acceptance_id: str = Field(description="Acceptance business ID that authorizes this custody event.")
    transfer_acceptance_version: int = Field(ge=1, description="Exact acceptance version that authorizes this custody event.")
    pickup_at: str = Field(description="UTC timestamp of the physical pickup or local intake event.")
    pickup_site: Literal["BRAS-MAIN"] = Field(description="Pickup site; the shared site in WNCRP's custody path.")
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE or VOID validity of this custody record.")


def _opening_offers() -> Dict[str, ReceivedTransferOffer]:
    """Opening received offer: TRO-2026-0009 v2 only (v1 was never sent)."""

    offer = ReceivedTransferOffer(
        transfer_offer_id="TRO-2026-0009",
        version=2,
        animal_id="ANI-2026-0162",
        shelter_id="BRAS",
        species="DOG",
        sex="MALE",
        breed="HOUND_MIX",
        age_weeks=156,
        weight_lb=48.0,
        reason="BEHAVIOR",
        available_at="2026-06-16",
        expires_at="2026-06-23",
        status="ACTIVE",
    )
    return {_version_key(offer.transfer_offer_id, offer.version): offer}


class MainModel(BaseModel):
    """Complete WNCRP console state."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="Current instant as an ISO 8601 UTC timestamp; owned by the runtime.",
    )
    time_zone: str = Field(
        default=DEFAULT_TIME_ZONE,
        description="IANA time zone used for every offer calendar date and local deadline.",
    )
    transfer_acceptance_seq: int = Field(
        default=0, ge=0, description="Last-issued numeric suffix of the TRA-#### acceptance ID allocator."
    )
    custody_seq: int = Field(
        default=0, ge=0, description="Last-issued numeric suffix of the CUS-#### custody ID allocator."
    )
    received_transfer_offers: Dict[str, ReceivedTransferOffer] = Field(
        default_factory=_opening_offers,
        description="Received BRAS offer versions keyed by transfer_offer_id@version.",
    )
    transfer_acceptances: Dict[str, TransferAcceptance] = Field(
        default_factory=dict,
        description="WNCRP acceptance versions keyed by transfer_acceptance_id@version.",
    )
    rescue_custody: Dict[str, RescueCustody] = Field(
        default_factory=dict,
        description="Local rescue-custody records keyed by custody_record_id.",
    )


# ----------------------------------------------------------- authoring policy

AUTHORING_POLICY = {
    "seed": ["/received_transfer_offers", "/transfer_acceptances", "/rescue_custody"],
    "advance": ["/received_transfer_offers"],
    "protected": [
        "/current_time",
        "/time_zone",
    ],
    "collections": {
        "/rescue_custody": {"key": "custody_record_id", "counter": "/custody_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check links between received offers, acceptances and custody rows."""

    offers = after.get("received_transfer_offers") or {}
    acceptances = after.get("transfer_acceptances") or {}
    custody = after.get("rescue_custody") or {}

    for acceptance in acceptances.values():
        acceptance_name = (
            f"transfer acceptance {acceptance.get('transfer_acceptance_id')} "
            f"version {acceptance.get('version')}"
        )
        offer = offers.get(
            _version_key(
                acceptance.get("transfer_offer_id"), acceptance.get("transfer_offer_version")
            )
        )
        if offer is None:
            raise ValueError(
                f"{acceptance_name} cites transfer offer {acceptance.get('transfer_offer_id')} "
                f"version {acceptance.get('transfer_offer_version')}, which is not in the received-offer "
                f"history; import that offer version before authoring the acceptance"
            )
        if acceptance.get("animal_id") != offer.get("animal_id"):
            raise ValueError(
                f"{acceptance_name} carries animal_id {acceptance.get('animal_id')} but its offer "
                f"{acceptance.get('transfer_offer_id')} version {acceptance.get('transfer_offer_version')} "
                f"carries animal_id {offer.get('animal_id')}; the acceptance animal must be derived from "
                f"the offer"
            )

    for record in custody.values():
        record_name = f"rescue custody record {record.get('custody_record_id')}"
        acceptance = acceptances.get(
            _version_key(
                record.get("transfer_acceptance_id"), record.get("transfer_acceptance_version")
            )
        )
        if acceptance is None:
            raise ValueError(
                f"{record_name} cites transfer acceptance {record.get('transfer_acceptance_id')} "
                f"version {record.get('transfer_acceptance_version')}, which does not exist; record the "
                f"decision with export_transfer_acceptance first"
            )
        if (
            record.get("transfer_offer_id") != acceptance.get("transfer_offer_id")
            or record.get("transfer_offer_version") != acceptance.get("transfer_offer_version")
        ):
            raise ValueError(
                f"{record_name} cites transfer offer {record.get('transfer_offer_id')} version "
                f"{record.get('transfer_offer_version')} but its acceptance "
                f"{record.get('transfer_acceptance_id')} version {record.get('transfer_acceptance_version')} "
                f"cites transfer offer {acceptance.get('transfer_offer_id')} version "
                f"{acceptance.get('transfer_offer_version')}; the custody record must copy the acceptance's "
                f"offer reference"
            )
        if (
            _version_key(record.get("transfer_offer_id"), record.get("transfer_offer_version"))
            not in offers
        ):
            raise ValueError(
                f"{record_name} cites transfer offer {record.get('transfer_offer_id')} version "
                f"{record.get('transfer_offer_version')}, which is not in the received-offer history"
            )

    if mode == "advance":
        for name in ("received_transfer_offers", "transfer_acceptances", "rescue_custody"):
            previous = before.get(name) or {}
            current = after.get(name) or {}
            for row_key, row_value in previous.items():
                if row_key not in current:
                    raise ValueError(
                        f"{name}[{row_key}] existed before this advance and cannot be removed; add new rows "
                        f"and leave committed history unchanged"
                    )
                if current[row_key] != row_value:
                    raise ValueError(
                        f"{name}[{row_key}] was modified during an advance; committed history must stay "
                        f"unchanged, so append a new row instead"
                    )


# ---------------------------------------------------------------- environment


class WncRescuePartners:
    """WNC Rescue Partners rescue-intake coordinator console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------- internals

    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time, "current_time")

    def _install(self, updates: dict) -> None:
        data = self.config.model_dump()
        data.update(updates)
        self.config = MainModel(**data)

    def _offer(self, offer_id: str, version: int) -> Optional[ReceivedTransferOffer]:
        return self.config.received_transfer_offers.get(_version_key(offer_id, version))

    def _current_offer(self, offer_id: str) -> Optional[ReceivedTransferOffer]:
        rows = [o for o in self.config.received_transfer_offers.values() if o.transfer_offer_id == offer_id]
        if not rows:
            return None
        return max(rows, key=lambda item: item.version)

    def _acceptance(self, acceptance_id: str, version: int) -> Optional[TransferAcceptance]:
        return self.config.transfer_acceptances.get(_version_key(acceptance_id, version))

    def _current_acceptance(self, acceptance_id: str) -> Optional[TransferAcceptance]:
        rows = [a for a in self.config.transfer_acceptances.values() if a.transfer_acceptance_id == acceptance_id]
        if not rows:
            return None
        return max(rows, key=lambda item: item.version)

    def _current_acceptances(self) -> List[TransferAcceptance]:
        latest: Dict[str, TransferAcceptance] = {}
        for acceptance in self.config.transfer_acceptances.values():
            seen = latest.get(acceptance.transfer_acceptance_id)
            if seen is None or acceptance.version > seen.version:
                latest[acceptance.transfer_acceptance_id] = acceptance
        return [latest[key] for key in sorted(latest)]

    def _offer_has_current_acceptance(self, offer_id: str, exclude_id: Optional[str] = None) -> bool:
        for acceptance in self._current_acceptances():
            if exclude_id is not None and acceptance.transfer_acceptance_id == exclude_id:
                continue
            if acceptance.transfer_offer_id == offer_id and acceptance.status == "ACTIVE":
                return True
        return False

    def _acceptance_has_custody(self, acceptance_id: str) -> Optional[RescueCustody]:
        for record in self.config.rescue_custody.values():
            if record.transfer_acceptance_id == acceptance_id:
                return record
        return None

    def _require_decidable_offer(self, offer: ReceivedTransferOffer) -> None:
        current = self._current_offer(offer.transfer_offer_id)
        if current is None or current.version != offer.version:
            latest = current.version if current is not None else "none"
            raise _Refusal(
                "offer_not_current",
                f"Transfer offer {offer.transfer_offer_id} version {offer.version} is not the current version "
                f"(current received version: {latest}); a decision may only name the current offer version.",
                "transfer_offer_version",
            )
        if current.status == "VOID":
            raise _Refusal(
                "offer_void",
                f"Transfer offer {offer.transfer_offer_id} version {offer.version} is VOID; no ACTIVE acceptance "
                f"may be exported against a withdrawn offer version.",
                "transfer_offer_version",
            )
        deadline = _local_day_end(current.expires_at, self.config.time_zone)
        now = self._now()
        if now > deadline:
            raise _Refusal(
                "offer_expired",
                f"Transfer offer {offer.transfer_offer_id} version {offer.version} lapsed at 23:59:59 "
                f"America/New_York on {current.expires_at} ({_fmt_ts(deadline)}); the current time is "
                f"{_fmt_ts(now)} so no decision can be exported.",
                "transfer_offer_id",
            )

    def _next_acceptance_id(self) -> tuple:
        prefix = f"TRA-{self._now().year}-"
        taken: Dict[str, bool] = {}
        for acceptance in self.config.transfer_acceptances.values():
            taken[acceptance.transfer_acceptance_id] = True
        highest = 0
        for business_id in taken:
            if business_id.startswith(prefix) and business_id[len(prefix):].isdigit():
                highest = max(highest, int(business_id[len(prefix):]))
        number = max(self.config.transfer_acceptance_seq, highest) + 1
        candidate = f"{prefix}{number:04d}"
        while candidate in taken:
            number += 1
            candidate = f"{prefix}{number:04d}"
        return candidate, number

    def _next_custody_id(self) -> tuple:
        prefix = f"CUS-{self._now().year}-"
        taken: Dict[str, bool] = {}
        for business_id in self.config.rescue_custody:
            taken[business_id] = True
        highest = 0
        for business_id in taken:
            if business_id.startswith(prefix) and business_id[len(prefix):].isdigit():
                highest = max(highest, int(business_id[len(prefix):]))
        number = max(self.config.custody_seq, highest) + 1
        candidate = f"{prefix}{number:04d}"
        while candidate in taken:
            number += 1
            candidate = f"{prefix}{number:04d}"
        return candidate, number

    # ---------------------------------------------------------------- tools

    @tool
    def import_transfer_offer(
        self,
        transfer_offer_id: str,
        version: int,
        animal_id: str,
        shelter_id: Literal["BRAS"],
        species: Literal["DOG", "CAT", "OTHER", "BAT"],
        sex: Literal["MALE", "FEMALE", "UNKNOWN"],
        breed: str,
        age_weeks: int,
        weight_lb: float,
        reason: Literal["BEHAVIOR", "MEDICAL", "CAPACITY", "OTHER"],
        available_at: str,
        expires_at: str,
        status: Literal["ACTIVE", "VOID"],
    ) -> dict:
        """Receive and store one complete versioned BRAS transfer-offer wire exactly as produced.

        Stores every wire value verbatim for the transfer_offer_id plus version pair; a higher
        version becomes current, a lower unseen version is retained only as history, and a current
        VOID version retires the offer for decisions. An exact duplicate returns duplicate_version
        and a different payload for an existing version returns version_conflict; both write nothing.

        Args:
            transfer_offer_id: BRAS offer business ID such as TRO-2026-0009; with version it identifies
                the record.
            version: Integer starting at 1; the highest version under the ID is current.
            animal_id: Animal business identifier supplied by BRAS.
            shelter_id: Must be BRAS, the only shelter authorized to produce this wire.
            species: DOG, CAT, OTHER or BAT.
            sex: MALE, FEMALE or UNKNOWN.
            breed: Free-text uppercase breed label as received.
            age_weeks: Integer age in weeks.
            weight_lb: Decimal pounds, stored exactly as received without rounding.
            reason: BEHAVIOR, MEDICAL, CAPACITY or OTHER.
            available_at: Local Buncombe County date YYYY-MM-DD; custody may begin at 00:00 local.
            expires_at: Local date YYYY-MM-DD; acceptance lapses at 23:59:59 America/New_York.
            status: ACTIVE, or VOID to retire this offer version.

        Returns:
            The stored offer with all 13 wire fields, or a refusal object with success false and an
            error code, message and field, leaving state unchanged.
        """
        try:
            offer_id = _req_str(transfer_offer_id, "transfer_offer_id")
            offer_version = _req_int(version, "version", minimum=1)
            animal = _req_str(animal_id, "animal_id")
            shelter = _req_choice(shelter_id, (SHELTER_PARTY_ID,), "shelter_id")
            species_code = _req_choice(species, SPECIES_CODES, "species")
            sex_code = _req_choice(sex, SEX_CODES, "sex")
            breed_label = _req_str(breed, "breed")
            weeks = _req_int(age_weeks, "age_weeks", minimum=0)
            pounds = _req_number(weight_lb, "weight_lb", minimum=0.0)
            reason_code = _req_choice(reason, REASON_CODES, "reason")
            available = _parse_local_date(available_at, "available_at")
            expires = _parse_local_date(expires_at, "expires_at")
            status_code = _req_choice(status, STATUS_CODES, "status")
            if available > expires:
                raise _Refusal(
                    "invalid_window",
                    f"available_at {available.isoformat()} is after expires_at {expires.isoformat()} for "
                    f"transfer offer {offer_id} version {offer_version}; the offer window must not be inverted.",
                    "available_at",
                )

            record = ReceivedTransferOffer(
                transfer_offer_id=offer_id,
                version=offer_version,
                animal_id=animal,
                shelter_id=shelter,
                species=species_code,
                sex=sex_code,
                breed=breed_label,
                age_weeks=weeks,
                weight_lb=pounds,
                reason=reason_code,
                available_at=available.isoformat(),
                expires_at=expires.isoformat(),
                status=status_code,
            )
            wire = _offer_wire(record)

            key = _version_key(offer_id, offer_version)
            existing = self.config.received_transfer_offers.get(key)
            if existing is not None:
                if _offer_wire(existing) == wire:
                    raise _Refusal(
                        "duplicate_version",
                        f"Transfer offer {offer_id} version {offer_version} is already imported with identical "
                        f"values; import a higher version to correct or retire it.",
                        "version",
                    )
                differing = [
                    name for name in wire if _offer_wire(existing)[name] != wire[name]
                ]
                raise _Refusal(
                    "version_conflict",
                    f"Transfer offer {offer_id} version {offer_version} is already imported with different "
                    f"values for {', '.join(sorted(differing))}; a correction must be sent as a new version "
                    f"of {offer_id}.",
                    "version",
                )

            new_offers = {k: v.model_dump() for k, v in self.config.received_transfer_offers.items()}
            new_offers[key] = record.model_dump()
            self._install({"received_transfer_offers": new_offers})
            return wire
        except _Refusal as refusal:
            return refusal.response()

    @tool
    def export_transfer_acceptance(
        self,
        transfer_offer_id: str,
        transfer_offer_version: int,
        decision: Literal["ACCEPTED", "DECLINED"],
        transfer_acceptance_id: Optional[str] = None,
        custody_effective_at: Optional[str] = None,
        status: Literal["ACTIVE", "VOID"] = "ACTIVE",
    ) -> dict:
        """Record WNCRP's decision for one received offer version and emit the transfer-acceptance wire.

        A new acceptance (no transfer_acceptance_id) needs status ACTIVE, the named offer version to be
        the current ACTIVE received version before its local expiry deadline, and no other current
        acceptance for that offer. An existing acceptance ID takes the next version unless it is VOID
        or already has rescue custody; VOID retires it with the same decision and offer reference.

        Args:
            transfer_offer_id: Received offer business ID whose version is being decided.
            transfer_offer_version: Exact received offer version being decided; a later offer version is
                never authorized by this acceptance.
            decision: ACCEPTED or DECLINED; a VOID revision must keep the current decision.
            transfer_acceptance_id: Existing TRA-2026-#### business ID to correct or void; omit to create
                a new acceptance ID.
            custody_effective_at: UTC timestamp required for an ACTIVE ACCEPTED version, at or after
                available_at 00:00:00 America/New_York and at or after the current time; null for
                DECLINED and VOID.
            status: ACTIVE for a normal decision or correction, VOID to retire an acceptance before
                custody; defaults to ACTIVE.

        Returns:
            The emitted acceptance wire (transfer_acceptance_id, version, offer reference, animal_id,
            decision, custody_effective_at, status), or a refusal envelope with an error code and no
            state change.
        """
        try:
            offer_id = _req_str(transfer_offer_id, "transfer_offer_id")
            offer_version = _req_int(transfer_offer_version, "transfer_offer_version", minimum=1)
            chosen = _req_choice(decision, DECISION_CODES, "decision")
            record_status = _req_choice(status, STATUS_CODES, "status")
            acceptance_id = (
                None
                if transfer_acceptance_id is None
                else _req_str(transfer_acceptance_id, "transfer_acceptance_id")
            )
            effective = (
                None
                if custody_effective_at is None
                else _parse_utc(custody_effective_at, "custody_effective_at")
            )

            offer = self._offer(offer_id, offer_version)
            if offer is None:
                raise _Refusal(
                    "offer_not_received",
                    f"Transfer offer {offer_id} version {offer_version} has not been received at WNCRP; import "
                    f"it with import_transfer_offer before deciding it.",
                    "transfer_offer_id",
                )

            new_seq = None
            if acceptance_id is None:
                if record_status != "ACTIVE":
                    raise _Refusal(
                        "invalid_status",
                        "A new transfer acceptance must be recorded with status ACTIVE; supply an existing "
                        "transfer_acceptance_id to retire an acceptance with VOID.",
                        "status",
                    )
                self._require_decidable_offer(offer)
                blocked = self._offer_has_current_acceptance(offer_id)
                if blocked:
                    raise _Refusal(
                        "offer_already_decided",
                        f"Transfer offer {offer_id} already has a current transfer acceptance; revise that "
                        f"acceptance or decide a later offer version.",
                        "transfer_offer_id",
                    )
                acceptance_id, new_seq = self._next_acceptance_id()
                version_no = 1
            else:
                current = self._current_acceptance(acceptance_id)
                if current is None:
                    raise _Refusal(
                        "acceptance_not_found",
                        f"Transfer acceptance {acceptance_id} does not exist at WNCRP; omit "
                        f"transfer_acceptance_id to create a new acceptance.",
                        "transfer_acceptance_id",
                    )
                if current.status == "VOID":
                    raise _Refusal(
                        "acceptance_void",
                        f"Transfer acceptance {acceptance_id} version {current.version} is VOID and that "
                        f"acceptance ID is terminal; record any later decision under a new "
                        f"transfer_acceptance_id.",
                        "transfer_acceptance_id",
                    )
                custody = self._acceptance_has_custody(acceptance_id)
                if custody is not None:
                    raise _Refusal(
                        "custody_terminal",
                        f"Transfer acceptance {acceptance_id} version {current.version} is terminal because "
                        f"rescue custody record {custody.custody_record_id} exists for it; a later reversal is "
                        f"recorded with record_local_intake, not a new acceptance version.",
                        "transfer_acceptance_id",
                    )
                version_no = current.version + 1
                if record_status == "VOID":
                    if (
                        offer_id != current.transfer_offer_id
                        or offer_version != current.transfer_offer_version
                    ):
                        raise _Refusal(
                            "invalid_offer_reference",
                            f"A VOID revision of acceptance {acceptance_id} version {current.version} must keep "
                            f"transfer_offer_id {current.transfer_offer_id} version "
                            f"{current.transfer_offer_version}.",
                            "transfer_offer_id",
                        )
                    if chosen != current.decision:
                        raise _Refusal(
                            "decision_mismatch",
                            f"A VOID revision of acceptance {acceptance_id} version {current.version} must keep "
                            f"decision {current.decision}.",
                            "decision",
                        )
                else:
                    self._require_decidable_offer(offer)
                    if self._offer_has_current_acceptance(offer_id, exclude_id=acceptance_id):
                        raise _Refusal(
                            "offer_already_decided",
                            f"Transfer offer {offer_id} already has another current transfer acceptance; revise "
                            f"that acceptance instead of adding a second decision.",
                            "transfer_offer_id",
                        )

            if record_status == "ACTIVE" and chosen == "ACCEPTED":
                if effective is None:
                    raise _Refusal(
                        "custody_effective_at_required",
                        f"An ACTIVE ACCEPTED transfer acceptance for offer {offer_id} version {offer.version} "
                        f"requires custody_effective_at as an ISO 8601 UTC timestamp.",
                        "custody_effective_at",
                    )
                available_start = _local_day_start(offer.available_at, self.config.time_zone)
                if effective < available_start:
                    raise _Refusal(
                        "custody_effective_at_before_available",
                        f"custody_effective_at {_fmt_ts(effective)} is before offer {offer_id} version "
                        f"{offer.version} available_at 00:00:00 America/New_York ({_fmt_ts(available_start)}).",
                        "custody_effective_at",
                    )
                now = self._now()
                if effective < now:
                    raise _Refusal(
                        "custody_effective_at_in_past",
                        f"custody_effective_at {_fmt_ts(effective)} is before the current time {_fmt_ts(now)}; "
                        f"an accepted custody-effective time cannot be in the past.",
                        "custody_effective_at",
                    )
                effective_text = _fmt_ts(effective)
            else:
                if effective is not None:
                    raise _Refusal(
                        "invalid_custody_effective_at",
                        f"custody_effective_at must be null or omitted for decision {chosen} with status "
                        f"{record_status}; only an ACTIVE ACCEPTED acceptance carries it.",
                        "custody_effective_at",
                    )
                effective_text = None

            record = TransferAcceptance(
                transfer_acceptance_id=acceptance_id,
                version=version_no,
                transfer_offer_id=offer.transfer_offer_id,
                transfer_offer_version=offer.version,
                animal_id=offer.animal_id,
                decision=chosen,
                custody_effective_at=effective_text,
                status=record_status,
            )
            wire = _acceptance_wire(record)
            new_acceptances = {k: v.model_dump() for k, v in self.config.transfer_acceptances.items()}
            new_acceptances[_version_key(acceptance_id, version_no)] = record.model_dump()
            updates = {"transfer_acceptances": new_acceptances}
            if new_seq is not None:
                updates["transfer_acceptance_seq"] = new_seq
            self._install(updates)
            return wire
        except _Refusal as refusal:
            return refusal.response()

    @tool
    def record_rescue_custody(
        self,
        transfer_acceptance_id: str,
        transfer_acceptance_version: int,
        pickup_at: str,
        pickup_site: Literal["BRAS-MAIN"],
    ) -> dict:
        """Record WNCRP's physical pickup at BRAS-MAIN, creating the local rescue-custody record.

        The acceptance ID and version must be the current ACTIVE ACCEPTED version with a custody-effective
        time, its named offer version must still be current and ACTIVE, and pickup_at must not be future,
        must be at or after custody_effective_at and at or after the offer's available_at 00:00 local. The
        first such record makes the acceptance terminal.

        Args:
            transfer_acceptance_id: Current acceptance business ID from export_transfer_acceptance or
                list_transfer_acceptances.
            transfer_acceptance_version: Exact acceptance version being picked up.
            pickup_at: UTC timestamp of the physical pickup; cannot be in the future.
            pickup_site: Must be BRAS-MAIN.

        Returns:
            The full custody record (custody_record_id, animal and acceptance/offer references, pickup_at,
            pickup_site, status), or a refusal envelope with an error code and no state change.
        """
        try:
            acceptance_id = _req_str(transfer_acceptance_id, "transfer_acceptance_id")
            acceptance_version = _req_int(transfer_acceptance_version, "transfer_acceptance_version", minimum=1)
            pickup = _parse_utc(pickup_at, "pickup_at")
            site = _req_choice(pickup_site, (PICKUP_SITE,), "pickup_site")

            acceptance = self._acceptance(acceptance_id, acceptance_version)
            if acceptance is None:
                raise _Refusal(
                    "acceptance_not_found",
                    f"Transfer acceptance {acceptance_id} version {acceptance_version} does not exist at WNCRP; "
                    f"use an ID and version returned by export_transfer_acceptance or list_transfer_acceptances.",
                    "transfer_acceptance_id",
                )
            current = self._current_acceptance(acceptance_id)
            if current is None or current.version != acceptance_version:
                latest = current.version if current is not None else "none"
                raise _Refusal(
                    "acceptance_not_current",
                    f"Transfer acceptance {acceptance_id} version {acceptance_version} is not current (current "
                    f"version: {latest}); only the current acceptance version can authorize a pickup.",
                    "transfer_acceptance_version",
                )
            if acceptance.status == "VOID":
                raise _Refusal(
                    "acceptance_void",
                    f"Transfer acceptance {acceptance_id} version {acceptance_version} is VOID and cannot "
                    f"authorize rescue custody.",
                    "transfer_acceptance_version",
                )
            if acceptance.decision != "ACCEPTED" or not acceptance.custody_effective_at:
                raise _Refusal(
                    "acceptance_not_accepted",
                    f"Transfer acceptance {acceptance_id} version {acceptance_version} is {acceptance.decision} "
                    f"without an ACCEPTED custody-effective time, so it cannot authorize rescue custody.",
                    "transfer_acceptance_version",
                )

            offer = self._offer(acceptance.transfer_offer_id, acceptance.transfer_offer_version)
            if offer is None:
                raise _Refusal(
                    "offer_not_received",
                    f"Transfer offer {acceptance.transfer_offer_id} version "
                    f"{acceptance.transfer_offer_version} named by acceptance {acceptance_id} is not in the "
                    f"received-offer history.",
                    "transfer_offer_id",
                )
            offer_current = self._current_offer(offer.transfer_offer_id)
            if offer_current is None or offer_current.version != offer.version:
                latest = offer_current.version if offer_current is not None else "none"
                raise _Refusal(
                    "offer_not_current",
                    f"Transfer offer {offer.transfer_offer_id} version {offer.version} named by acceptance "
                    f"{acceptance_id} is no longer current (current version: {latest}); import and decide the "
                    f"current version before recording pickup.",
                    "transfer_offer_version",
                )
            if offer_current.status == "VOID":
                raise _Refusal(
                    "offer_void",
                    f"Transfer offer {offer.transfer_offer_id} version {offer.version} is VOID; rescue custody "
                    f"cannot be recorded against a withdrawn offer version.",
                    "status",
                )

            now = self._now()
            if pickup > now:
                raise _Refusal(
                    "pickup_in_future",
                    f"pickup_at {_fmt_ts(pickup)} is after the current time {_fmt_ts(now)}; a pickup is recorded "
                    f"after it happens.",
                    "pickup_at",
                )
            effective = _parse_utc(acceptance.custody_effective_at, "custody_effective_at")
            if pickup < effective:
                raise _Refusal(
                    "pickup_too_early",
                    f"pickup_at {_fmt_ts(pickup)} is before transfer acceptance {acceptance_id} version "
                    f"{acceptance_version} custody_effective_at {_fmt_ts(effective)}; custody passes to WNCRP no "
                    f"earlier than that instant.",
                    "pickup_at",
                )
            available_start = _local_day_start(offer.available_at, self.config.time_zone)
            if pickup < available_start:
                raise _Refusal(
                    "pickup_too_early",
                    f"pickup_at {_fmt_ts(pickup)} is before transfer offer {offer.transfer_offer_id} version "
                    f"{offer.version} available_at 00:00:00 America/New_York ({_fmt_ts(available_start)}).",
                    "pickup_at",
                )
            for existing in self.config.rescue_custody.values():
                if (
                    existing.transfer_acceptance_id == acceptance_id
                    and existing.transfer_acceptance_version == acceptance_version
                ):
                    raise _Refusal(
                        "custody_already_recorded",
                        f"Rescue custody record {existing.custody_record_id} already exists for transfer "
                        f"acceptance {acceptance_id} version {acceptance_version}; use record_local_intake for a "
                        f"later local intake or correction.",
                        "transfer_acceptance_id",
                    )

            record_id, number = self._next_custody_id()
            record = RescueCustody(
                custody_record_id=record_id,
                animal_id=acceptance.animal_id,
                transfer_offer_id=acceptance.transfer_offer_id,
                transfer_offer_version=acceptance.transfer_offer_version,
                transfer_acceptance_id=acceptance_id,
                transfer_acceptance_version=acceptance_version,
                pickup_at=_fmt_ts(pickup),
                pickup_site=site,
                status="ACTIVE",
            )
            wire = _custody_wire(record)
            new_custody = {k: v.model_dump() for k, v in self.config.rescue_custody.items()}
            new_custody[record_id] = record.model_dump()
            self._install({"rescue_custody": new_custody, "custody_seq": number})
            return wire
        except _Refusal as refusal:
            return refusal.response()

    @tool
    def record_local_intake(
        self,
        animal_id: str,
        transfer_acceptance_id: str,
        transfer_acceptance_version: int,
        pickup_at: str,
        pickup_site: Literal["BRAS-MAIN"],
        corrects_custody_record_id: Optional[str] = None,
    ) -> dict:
        """Create a fresh local rescue-custody record for an animal already in WNCRP custody after pickup.

        Used for a later reversal or post-custody correction without changing any offer or acceptance
        wire. The referenced acceptance version must be the current ACTIVE ACCEPTED version with at least
        one existing custody record; pickup_at must not be future and must be at or after that acceptance's
        custody_effective_at. Supplying corrects_custody_record_id marks that ACTIVE record VOID but visible.

        Args:
            animal_id: Animal taken into local rescue custody; may differ from the acceptance animal only to
                correct a wrong-animal pickup.
            transfer_acceptance_id: Terminal acceptance business ID that already has a custody record.
            transfer_acceptance_version: Exact terminal acceptance version being referenced.
            pickup_at: UTC timestamp of the local intake or corrected pickup; cannot be in the future.
            pickup_site: Must be BRAS-MAIN.
            corrects_custody_record_id: Optional existing ACTIVE custody_record_id to mark VOID as
                superseded; omit for a new reversal intake.

        Returns:
            The new custody record (custody_record_id, animal and acceptance/offer references, pickup_at,
            pickup_site, status), or a refusal envelope with an error code and no state change.
        """
        try:
            animal = _req_str(animal_id, "animal_id")
            acceptance_id = _req_str(transfer_acceptance_id, "transfer_acceptance_id")
            acceptance_version = _req_int(transfer_acceptance_version, "transfer_acceptance_version", minimum=1)
            pickup = _parse_utc(pickup_at, "pickup_at")
            site = _req_choice(pickup_site, (PICKUP_SITE,), "pickup_site")
            corrects = (
                None
                if corrects_custody_record_id is None
                else _req_str(corrects_custody_record_id, "corrects_custody_record_id")
            )

            acceptance = self._acceptance(acceptance_id, acceptance_version)
            if acceptance is None:
                raise _Refusal(
                    "acceptance_not_found",
                    f"Transfer acceptance {acceptance_id} version {acceptance_version} does not exist at WNCRP; "
                    f"use an ID and version returned by export_transfer_acceptance or list_transfer_acceptances.",
                    "transfer_acceptance_id",
                )
            current = self._current_acceptance(acceptance_id)
            if current is None or current.version != acceptance_version:
                latest = current.version if current is not None else "none"
                raise _Refusal(
                    "acceptance_not_current",
                    f"Transfer acceptance {acceptance_id} version {acceptance_version} is not current (current "
                    f"version: {latest}); a local intake must cite the current acceptance version.",
                    "transfer_acceptance_version",
                )
            if acceptance.status == "VOID":
                raise _Refusal(
                    "acceptance_void",
                    f"Transfer acceptance {acceptance_id} version {acceptance_version} is VOID and cannot be "
                    f"cited by a local intake.",
                    "transfer_acceptance_version",
                )
            if acceptance.decision != "ACCEPTED" or not acceptance.custody_effective_at:
                raise _Refusal(
                    "acceptance_not_accepted",
                    f"Transfer acceptance {acceptance_id} version {acceptance_version} is {acceptance.decision} "
                    f"without an ACCEPTED custody-effective time, so no animal custody can be based on it.",
                    "transfer_acceptance_version",
                )
            existing_custody = [
                record
                for record in self.config.rescue_custody.values()
                if record.transfer_acceptance_id == acceptance_id
                and record.transfer_acceptance_version == acceptance_version
            ]
            if not existing_custody:
                raise _Refusal(
                    "custody_not_passed",
                    f"Transfer acceptance {acceptance_id} version {acceptance_version} has no recorded rescue "
                    f"custody; record the physical pickup with record_rescue_custody first.",
                    "transfer_acceptance_id",
                )

            offer = self._offer(acceptance.transfer_offer_id, acceptance.transfer_offer_version)
            if offer is None:
                raise _Refusal(
                    "offer_not_received",
                    f"Transfer offer {acceptance.transfer_offer_id} version "
                    f"{acceptance.transfer_offer_version} named by acceptance {acceptance_id} is not in the "
                    f"received-offer history.",
                    "transfer_offer_id",
                )

            now = self._now()
            if pickup > now:
                raise _Refusal(
                    "pickup_in_future",
                    f"pickup_at {_fmt_ts(pickup)} is after the current time {_fmt_ts(now)}; a local intake is "
                    f"recorded after it happens.",
                    "pickup_at",
                )
            effective = _parse_utc(acceptance.custody_effective_at, "custody_effective_at")
            if pickup < effective:
                raise _Refusal(
                    "pickup_too_early",
                    f"pickup_at {_fmt_ts(pickup)} is before transfer acceptance {acceptance_id} version "
                    f"{acceptance_version} custody_effective_at {_fmt_ts(effective)}.",
                    "pickup_at",
                )
            available_start = _local_day_start(offer.available_at, self.config.time_zone)
            if pickup < available_start:
                raise _Refusal(
                    "pickup_too_early",
                    f"pickup_at {_fmt_ts(pickup)} is before transfer offer {offer.transfer_offer_id} version "
                    f"{offer.version} available_at 00:00:00 America/New_York ({_fmt_ts(available_start)}).",
                    "pickup_at",
                )

            if corrects is not None:
                target = self.config.rescue_custody.get(corrects)
                if target is None:
                    raise _Refusal(
                        "custody_record_not_found",
                        f"Custody record {corrects} does not exist for animal {animal}; omit "
                        f"corrects_custody_record_id to record a new reversal intake.",
                        "corrects_custody_record_id",
                    )
                if target.status != "ACTIVE":
                    raise _Refusal(
                        "custody_record_void",
                        f"Custody record {corrects} is VOID and cannot be corrected again; supply the current "
                        f"ACTIVE custody_record_id for animal {target.animal_id}.",
                        "corrects_custody_record_id",
                    )

            record_id, number = self._next_custody_id()
            record = RescueCustody(
                custody_record_id=record_id,
                animal_id=animal,
                transfer_offer_id=acceptance.transfer_offer_id,
                transfer_offer_version=acceptance.transfer_offer_version,
                transfer_acceptance_id=acceptance_id,
                transfer_acceptance_version=acceptance_version,
                pickup_at=_fmt_ts(pickup),
                pickup_site=site,
                status="ACTIVE",
            )
            wire = _custody_wire(record)
            new_custody = {k: v.model_dump() for k, v in self.config.rescue_custody.items()}
            new_custody[record_id] = record.model_dump()
            if corrects is not None:
                superseded = self.config.rescue_custody[corrects].model_copy(update={"status": "VOID"})
                new_custody[corrects] = superseded.model_dump()
            self._install({"rescue_custody": new_custody, "custody_seq": number})
            return wire
        except _Refusal as refusal:
            return refusal.response()

    @tool
    def list_transfer_offers(
        self,
        transfer_offer_id: Optional[str] = None,
        version: Optional[int] = None,
        animal_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received transfer-offer versions with their wire values and current-version flags.

        Read-only. Rows are ordered by transfer_offer_id then version; is_current is true only for the
        highest received version under its transfer_offer_id, including a current VOID version.

        Args:
            transfer_offer_id: Filter to one offer business ID and its full version history.
            version: Filter to one stored version.
            animal_id: Filter to offers for one animal.
            status: Filter by version status, ACTIVE or VOID.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            An object with items (all 13 wire fields plus is_current), total, limit and offset, or a refusal
            envelope for invalid filters or pagination.
        """
        try:
            page_size = _req_int(limit, "limit", minimum=1)
            if page_size > 200:
                raise _Refusal("invalid_pagination", "limit must be between 1 and 200.", "limit")
            start = _req_int(offset, "offset", minimum=0)
            offer_filter = None if transfer_offer_id is None else _req_str(transfer_offer_id, "transfer_offer_id")
            animal_filter = None if animal_id is None else _req_str(animal_id, "animal_id")
            version_filter = None if version is None else _req_int(version, "version", minimum=1)
            status_filter = None if status is None else _req_choice(status, STATUS_CODES, "status")

            rows = sorted(
                self.config.received_transfer_offers.values(),
                key=lambda item: (item.transfer_offer_id, item.version),
            )
            current_versions: Dict[str, int] = {}
            for offer in rows:
                known = current_versions.get(offer.transfer_offer_id)
                if known is None or offer.version > known:
                    current_versions[offer.transfer_offer_id] = offer.version

            selected: List[dict] = []
            for offer in rows:
                if offer_filter is not None and offer.transfer_offer_id != offer_filter:
                    continue
                if version_filter is not None and offer.version != version_filter:
                    continue
                if animal_filter is not None and offer.animal_id != animal_filter:
                    continue
                if status_filter is not None and offer.status != status_filter:
                    continue
                item = _offer_wire(offer)
                item["is_current"] = current_versions[offer.transfer_offer_id] == offer.version
                selected.append(item)
            return {
                "items": selected[start:start + page_size],
                "total": len(selected),
                "limit": page_size,
                "offset": start,
            }
        except _Refusal as refusal:
            return refusal.response()

    @tool
    def list_transfer_acceptances(
        self,
        transfer_acceptance_id: Optional[str] = None,
        transfer_offer_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        decision: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List WNCRP's transfer-acceptance versions with every wire field and current-version flags.

        Read-only. Rows are ordered by transfer_acceptance_id then version; is_current is true only for
        the highest version under its transfer_acceptance_id, including a current VOID version.

        Args:
            transfer_acceptance_id: Filter to one acceptance business ID and its full version history.
            transfer_offer_id: Filter to acceptances naming one offer business ID.
            animal_id: Filter to acceptances for one animal.
            decision: Filter by decision, ACCEPTED or DECLINED.
            status: Filter by version status, ACTIVE or VOID.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            An object with items (all 8 wire fields plus is_current), total, limit and offset, or a refusal
            envelope for invalid filters or pagination.
        """
        try:
            page_size = _req_int(limit, "limit", minimum=1)
            if page_size > 200:
                raise _Refusal("invalid_pagination", "limit must be between 1 and 200.", "limit")
            start = _req_int(offset, "offset", minimum=0)
            acceptance_filter = (
                None
                if transfer_acceptance_id is None
                else _req_str(transfer_acceptance_id, "transfer_acceptance_id")
            )
            offer_filter = None if transfer_offer_id is None else _req_str(transfer_offer_id, "transfer_offer_id")
            animal_filter = None if animal_id is None else _req_str(animal_id, "animal_id")
            decision_filter = None if decision is None else _req_choice(decision, DECISION_CODES, "decision")
            status_filter = None if status is None else _req_choice(status, STATUS_CODES, "status")

            rows = sorted(
                self.config.transfer_acceptances.values(),
                key=lambda item: (item.transfer_acceptance_id, item.version),
            )
            current_versions: Dict[str, int] = {}
            for acceptance in rows:
                known = current_versions.get(acceptance.transfer_acceptance_id)
                if known is None or acceptance.version > known:
                    current_versions[acceptance.transfer_acceptance_id] = acceptance.version

            selected: List[dict] = []
            for acceptance in rows:
                if acceptance_filter is not None and acceptance.transfer_acceptance_id != acceptance_filter:
                    continue
                if offer_filter is not None and acceptance.transfer_offer_id != offer_filter:
                    continue
                if animal_filter is not None and acceptance.animal_id != animal_filter:
                    continue
                if decision_filter is not None and acceptance.decision != decision_filter:
                    continue
                if status_filter is not None and acceptance.status != status_filter:
                    continue
                item = _acceptance_wire(acceptance)
                item["is_current"] = (
                    current_versions[acceptance.transfer_acceptance_id] == acceptance.version
                )
                selected.append(item)
            return {
                "items": selected[start:start + page_size],
                "total": len(selected),
                "limit": page_size,
                "offset": start,
            }
        except _Refusal as refusal:
            return refusal.response()

    @tool
    def list_rescue_custody(
        self,
        animal_id: Optional[str] = None,
        transfer_acceptance_id: Optional[str] = None,
        transfer_offer_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List WNCRP's local rescue-custody records with the latest active record per animal marked current.

        Read-only. Rows are ordered by custody_record_id; is_current is true only for the highest-numbered
        ACTIVE custody record for its animal_id, so VOID records stay readable as history.

        Args:
            animal_id: Filter to custody records for one animal.
            transfer_acceptance_id: Filter to custody records citing one acceptance business ID.
            transfer_offer_id: Filter to custody records citing one offer business ID.
            status: Filter by custody record status, ACTIVE or VOID.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            An object with items (all custody fields plus is_current), total, limit and offset, or a refusal
            envelope for invalid filters or pagination.
        """
        try:
            page_size = _req_int(limit, "limit", minimum=1)
            if page_size > 200:
                raise _Refusal("invalid_pagination", "limit must be between 1 and 200.", "limit")
            start = _req_int(offset, "offset", minimum=0)
            animal_filter = None if animal_id is None else _req_str(animal_id, "animal_id")
            acceptance_filter = (
                None
                if transfer_acceptance_id is None
                else _req_str(transfer_acceptance_id, "transfer_acceptance_id")
            )
            offer_filter = None if transfer_offer_id is None else _req_str(transfer_offer_id, "transfer_offer_id")
            status_filter = None if status is None else _req_choice(status, STATUS_CODES, "status")

            rows = sorted(self.config.rescue_custody.values(), key=_custody_sort_key)
            current_by_animal: Dict[str, RescueCustody] = {}
            for record in rows:
                if record.status != "ACTIVE":
                    continue
                known = current_by_animal.get(record.animal_id)
                if known is None or _custody_sort_key(record) > _custody_sort_key(known):
                    current_by_animal[record.animal_id] = record

            selected: List[dict] = []
            for record in rows:
                if animal_filter is not None and record.animal_id != animal_filter:
                    continue
                if acceptance_filter is not None and record.transfer_acceptance_id != acceptance_filter:
                    continue
                if offer_filter is not None and record.transfer_offer_id != offer_filter:
                    continue
                if status_filter is not None and record.status != status_filter:
                    continue
                item = _custody_wire(record)
                current_record = current_by_animal.get(record.animal_id)
                item["is_current"] = (
                    current_record is not None
                    and current_record.custody_record_id == record.custody_record_id
                )
                selected.append(item)
            return {
                "items": selected[start:start + page_size],
                "total": len(selected),
                "limit": page_size,
                "offset": start,
            }
        except _Refusal as refusal:
            return refusal.response()


DATABASE_SCHEMA = [ReceivedTransferOffer, TransferAcceptance, RescueCustody, MainModel]

TOOL_CLASS = WncRescuePartners
