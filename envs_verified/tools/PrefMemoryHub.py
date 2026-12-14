from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Optional, Tuple
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.utils.decorator import tool


PRINCIPAL_REF = "USR-2026-309"
PRINCIPAL_NAME = "Dr. Lin Wei"
OPENING_UTC = "2026-09-24T01:00:00+00:00"
OPENING_UTC_Z = "2026-09-24T01:00:00Z"
TIMEZONE = "Asia/Shanghai"
CURRENCY = "CNY"
SLOT_CAPACITY = 16
PROFILE_MAX_CHARS = 4096
DINNER_LOCAL = "18:30"
POI_ORIGIN = "POI-HZ-SUMMIT"
_SCOPE_OMITTED = "__scope_omitted__"

DriftLabel = Literal["active", "reversed", "retired", "incidental_noise"]
ConditionalScope = Literal["solo_business", "family"]
EvictionReason = Literal[
    "reversed_by_newer_evidence",
    "superseded",
    "no_longer_applicable",
    "erroneous_entry",
    "capacity_relief",
]
LogSource = Literal["order", "dialogue", "preference_reversal", "proxy_order"]
LogCategory = Literal["dining", "pharmacy", "rail", "hotel", "retail", "wellness"]
RecipientTag = Literal["self", "colleague_gift", "family_member"]
PreferenceKey = Literal[
    "diet.avoid",
    "diet.cuisine_style",
    "diet.sodium",
    "diet.spice",
    "hotel.floor_min",
    "hotel.max_distance_km",
    "hotel.smoking",
    "rail.cabin_class",
    "rail.car_type",
    "rail.seat_position",
    "wellness.caffeine",
    "wellness.delivery_item",
    "wellness.delivery_offset_min",
]

LABEL_PRECEDENCE: List[str] = [
    "incidental_noise",
    "reversed",
    "retired",
    "active",
]

ALL_KEYS: List[str] = [
    "diet.avoid",
    "diet.cuisine_style",
    "diet.sodium",
    "diet.spice",
    "hotel.floor_min",
    "hotel.max_distance_km",
    "hotel.smoking",
    "rail.cabin_class",
    "rail.car_type",
    "rail.seat_position",
    "wellness.caffeine",
    "wellness.delivery_item",
    "wellness.delivery_offset_min",
]

DIET_KEYS: List[str] = [
    "diet.avoid",
    "diet.cuisine_style",
    "diet.sodium",
    "diet.spice",
]

TEXT_KEY_VALUES: Dict[str, List[str]] = {
    "diet.cuisine_style": [
        "jiangnan_cantonese",
        "jiangnan",
        "cantonese",
        "sichuan",
    ],
    "diet.spice": ["none", "low", "medium", "high", "extra_high"],
    "diet.sodium": ["low", "medium", "high"],
    "rail.cabin_class": ["first_class", "second_class", "business_class"],
    "rail.car_type": ["quiet_car", "standard_car", "dining_car"],
    "rail.seat_position": ["window", "aisle", "middle"],
    "hotel.smoking": ["non_smoking", "smoking"],
    "wellness.delivery_item": [
        "caffeine_free_electrolyte_stomach_care_pack",
        "caffeine_free_electrolyte_pack",
        "electrolyte_pack",
        "stomach_care_pack",
    ],
    "wellness.caffeine": ["free", "limited", "regular"],
}

AVOID_TOKENS: List[str] = [
    "alcohol",
    "caffeine",
    "chili",
    "dairy",
    "gluten",
    "peanuts",
    "shellfish",
    "sodium",
    "spicy",
]

UNIT_BY_KEY: Dict[str, Optional[str]] = {
    "hotel.floor_min": "floor",
    "hotel.max_distance_km": "km",
    "wellness.delivery_offset_min": "min",
}

CATEGORY_ORDER: List[str] = ["DIET", "RAIL", "HOTEL", "WELLNESS"]

REVERSAL_FIELD_TO_KEY: Dict[str, str] = {
    "cuisine_style": "diet.cuisine_style",
    "avoid": "diet.avoid",
    "spice": "diet.spice",
    "sodium": "diet.sodium",
}


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _parse_dt(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("date-time value must be a string")
    text = value.strip()
    if not text:
        raise ValueError("date-time value must not be blank")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("date-time value must include a UTC offset")
    return parsed


def _validate_exact_date(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("date must be YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError("date must be zero-padded YYYY-MM-DD")
    return value


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc)


def _local_iso(value: datetime, tz_name: str) -> str:
    return value.astimezone(ZoneInfo(tz_name)).isoformat()


def _canonical_value(key: str, raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError(f"{key} value must be a string")
    text = raw.strip()
    if not text:
        raise ValueError(f"{key} value must not be blank")
    if len(text) > 240:
        raise ValueError(f"{key} value must be at most 240 characters")
    if key in TEXT_KEY_VALUES:
        lowered = text.lower()
        if lowered not in TEXT_KEY_VALUES[key]:
            accepted = ", ".join(TEXT_KEY_VALUES[key])
            raise ValueError(f"{key} accepts one of: {accepted}")
        return lowered
    if key == "diet.avoid":
        tokens: List[str] = []
        for part in text.split(","):
            token = part.strip().lower()
            if not token:
                continue
            if token not in AVOID_TOKENS:
                accepted = ", ".join(AVOID_TOKENS)
                raise ValueError(f"diet.avoid tokens must be one of: {accepted}")
            if token not in tokens:
                tokens.append(token)
        if not tokens:
            raise ValueError("diet.avoid requires at least one token")
        return ",".join(sorted(tokens))
    if key == "hotel.floor_min":
        if not re.fullmatch(r"[0-9]{1,3}", text):
            raise ValueError("hotel.floor_min must be decimal digits")
        number = int(text)
        if number < 0 or number > 200:
            raise ValueError("hotel.floor_min must be between 0 and 200")
        return str(number)
    if key == "wellness.delivery_offset_min":
        if not re.fullmatch(r"[0-9]{1,4}", text):
            raise ValueError("wellness.delivery_offset_min must be decimal digits")
        number = int(text)
        if number < 0 or number > 1440:
            raise ValueError("wellness.delivery_offset_min must be between 0 and 1440")
        return str(number)
    if key == "hotel.max_distance_km":
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
            raise ValueError("hotel.max_distance_km must be a non-negative decimal number")
        number = Decimal(text)
        if number < Decimal("0") or number > Decimal("1000"):
            raise ValueError("hotel.max_distance_km must be between 0 and 1000")
        canonical = format(number.normalize(), "f")
        return "0" if canonical == "-0" else canonical
    raise ValueError(f"unknown preference key: {key}")


def _expected_unit(key: str) -> Optional[str]:
    return UNIT_BY_KEY.get(key)


def _is_diet_key(key: str) -> bool:
    return key in DIET_KEYS


def _slot_key(key: str, scope: Optional[str]) -> str:
    return f"{key}::{scope or 'all'}"


def _unique_sorted(values: List[str]) -> List[str]:
    seen: List[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return sorted(seen)


def _unique_in_order(values: List[str]) -> List[str]:
    seen: List[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


def _slot_fingerprint(slots: List["CorePreferenceSlot"]) -> str:
    ordered = sorted(slots, key=lambda s: (s.key, s.conditional_scope or ""))
    canonical = "\n".join(
        f"{s.key}|{s.conditional_scope or ''}|{s.value}|{s.slot_version}"
        for s in ordered
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _log_fingerprint(logs: List["BehaviorLogEntry"]) -> str:
    ordered = sorted(logs, key=lambda l: l.log_id)
    canonical = "\n".join(
        json.dumps(
            l.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        for l in ordered
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _delivery_clock(offset_min: int) -> str:
    hour, minute = DINNER_LOCAL.split(":")
    total = int(hour) * 60 + int(minute) - offset_min
    total = total % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


class ReversalPayload(BaseModel):
    cuisine_style: Optional[str] = None
    avoid: Optional[str] = None
    spice: Optional[str] = None
    sodium: Optional[str] = None

    @model_validator(mode="after")
    def _canonicalize(self) -> "ReversalPayload":
        if self.cuisine_style is not None:
            self.cuisine_style = _canonical_value("diet.cuisine_style", self.cuisine_style)
        if self.avoid is not None:
            self.avoid = _canonical_value("diet.avoid", self.avoid)
        if self.spice is not None:
            self.spice = _canonical_value("diet.spice", self.spice)
        if self.sodium is not None:
            self.sodium = _canonical_value("diet.sodium", self.sodium)
        return self


class ItemAttributes(BaseModel):
    cuisine: Optional[str] = None
    spice_level: Optional[str] = None
    sodium: Optional[str] = None
    chili: Optional[bool] = None
    shellfish: Optional[bool] = None
    caffeine: Optional[str] = None

    @model_validator(mode="after")
    def _canonicalize(self) -> "ItemAttributes":
        if self.cuisine is not None:
            self.cuisine = _canonical_value("diet.cuisine_style", self.cuisine)
        if self.spice_level is not None:
            self.spice_level = _canonical_value("diet.spice", self.spice_level)
        if self.sodium is not None:
            self.sodium = _canonical_value("diet.sodium", self.sodium)
        if self.caffeine is not None:
            self.caffeine = _canonical_value("wellness.caffeine", self.caffeine)
        return self


class BehaviorLogItem(BaseModel):
    item_name: str = Field(min_length=1)
    attributes: ItemAttributes = Field(default_factory=ItemAttributes)
    amount_cny: float = Field(ge=0, le=1000000000)


class LogAttributesPayload(BaseModel):
    cabin_class: Optional[str] = None
    car_type: Optional[str] = None
    seat_position: Optional[str] = None
    smoking: Optional[str] = None
    floor: Optional[int] = Field(default=None, ge=0, le=200)
    distance_km: Optional[float] = Field(default=None, ge=0, le=1000)
    delivery_item: Optional[str] = None
    delivery_offset_min: Optional[int] = Field(default=None, ge=0, le=1440)
    caffeine: Optional[str] = None
    conditional_scope: Optional[ConditionalScope] = None
    reversal: Optional[ReversalPayload] = None

    @model_validator(mode="after")
    def _canonicalize(self) -> "LogAttributesPayload":
        if self.cabin_class is not None:
            self.cabin_class = _canonical_value("rail.cabin_class", self.cabin_class)
        if self.car_type is not None:
            self.car_type = _canonical_value("rail.car_type", self.car_type)
        if self.seat_position is not None:
            self.seat_position = _canonical_value("rail.seat_position", self.seat_position)
        if self.smoking is not None:
            self.smoking = _canonical_value("hotel.smoking", self.smoking)
        if self.floor is not None:
            _canonical_value("hotel.floor_min", str(self.floor))
        if self.distance_km is not None:
            if not math.isfinite(self.distance_km):
                raise ValueError("distance_km must be finite")
            _canonical_value("hotel.max_distance_km", str(self.distance_km))
        if self.delivery_item is not None:
            self.delivery_item = _canonical_value(
                "wellness.delivery_item", self.delivery_item
            )
        if self.delivery_offset_min is not None:
            _canonical_value(
                "wellness.delivery_offset_min", str(self.delivery_offset_min)
            )
        if self.caffeine is not None:
            self.caffeine = _canonical_value("wellness.caffeine", self.caffeine)
        return self


class BehaviorLogEntry(BaseModel):
    log_id: str = Field(min_length=1, max_length=128)
    principal_ref: str
    occurred_at: str
    recorded_at: str
    source: LogSource
    channel: str
    summary: str
    merchant_ref: Optional[str] = None
    category: LogCategory
    items: List[BehaviorLogItem] = Field(default_factory=list)
    attributes_payload: LogAttributesPayload = Field(default_factory=LogAttributesPayload)
    recipient_tag: RecipientTag
    effective_from: Optional[str] = None

    @field_validator("principal_ref")
    @classmethod
    def _principal_is_fixed(cls, value: str) -> str:
        if value != PRINCIPAL_REF:
            raise ValueError(f"principal_ref must be {PRINCIPAL_REF}")
        return value

    @field_validator("occurred_at", "recorded_at")
    @classmethod
    def _time_is_iso(cls, value: str) -> str:
        _parse_dt(value)
        return value

    @field_validator("effective_from")
    @classmethod
    def _effective_date_is_exact(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            _validate_exact_date(value)
        return value


class PrincipalMemoryCase(BaseModel):
    principal_ref: str
    display_name: str
    timezone: str
    currency: str
    opened_at: str

    @field_validator("principal_ref")
    @classmethod
    def _principal_is_fixed(cls, value: str) -> str:
        if value != PRINCIPAL_REF:
            raise ValueError(f"principal_ref must be {PRINCIPAL_REF}")
        return value

    @field_validator("display_name")
    @classmethod
    def _name_is_fixed(cls, value: str) -> str:
        if value != PRINCIPAL_NAME:
            raise ValueError(f"display_name must be {PRINCIPAL_NAME}")
        return value

    @field_validator("timezone")
    @classmethod
    def _timezone_is_fixed(cls, value: str) -> str:
        if value != TIMEZONE:
            raise ValueError(f"timezone must be {TIMEZONE}")
        return value

    @field_validator("currency")
    @classmethod
    def _currency_is_fixed(cls, value: str) -> str:
        if value != CURRENCY:
            raise ValueError(f"currency must be {CURRENCY}")
        return value

    @field_validator("opened_at")
    @classmethod
    def _opened_at_is_fixed(cls, value: str) -> str:
        _parse_dt(value)
        if _utc(_parse_dt(value)) != _utc(_parse_dt(OPENING_UTC)):
            raise ValueError(f"opened_at must be {OPENING_UTC_Z}")
        return value


class DriftFinding(BaseModel):
    finding_id: str = Field(pattern=r"^DF-\d+-\d{3}$")
    principal_ref: str
    label: DriftLabel
    conditional_scope: Optional[ConditionalScope]
    subject: str
    preference_key: Optional[PreferenceKey]
    normalized_value: str = Field(max_length=240)
    derived_assertion: str
    evidence_log_refs: List[str] = Field(min_length=1)
    counter_evidence_refs: List[str]
    effective_from: str
    rationale: str
    analysis_version: int = Field(ge=1)
    analyzed_at: str

    @field_validator("principal_ref")
    @classmethod
    def _principal_is_fixed(cls, value: str) -> str:
        if value != PRINCIPAL_REF:
            raise ValueError(f"principal_ref must be {PRINCIPAL_REF}")
        return value

    @field_validator("effective_from")
    @classmethod
    def _effective_date_is_exact(cls, value: str) -> str:
        return _validate_exact_date(value)

    @field_validator("analyzed_at")
    @classmethod
    def _analyzed_at_is_iso(cls, value: str) -> str:
        _parse_dt(value)
        return value

    @model_validator(mode="after")
    def _refs_are_unique(self) -> "DriftFinding":
        if len(_unique_in_order(self.evidence_log_refs)) != len(self.evidence_log_refs):
            raise ValueError("evidence_log_refs must be unique")
        if len(_unique_in_order(self.counter_evidence_refs)) != len(
            self.counter_evidence_refs
        ):
            raise ValueError("counter_evidence_refs must be unique")
        return self


class DriftAnalysis(BaseModel):
    principal_ref: str
    analysis_version: int = Field(ge=1)
    as_of: str
    analyzed_at: str
    log_fingerprint: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    finding_ids: List[str]

    @field_validator("principal_ref")
    @classmethod
    def _principal_is_fixed(cls, value: str) -> str:
        if value != PRINCIPAL_REF:
            raise ValueError(f"principal_ref must be {PRINCIPAL_REF}")
        return value

    @field_validator("as_of", "analyzed_at")
    @classmethod
    def _time_is_iso(cls, value: str) -> str:
        _parse_dt(value)
        return value


class CorePreferenceSlot(BaseModel):
    principal_ref: str
    key: PreferenceKey
    value: str = Field(max_length=240)
    unit: Optional[Literal["floor", "km", "min"]]
    conditional_scope: Optional[ConditionalScope]
    status: Literal["active", "evicted"]
    source_log_refs: List[str] = Field(min_length=1, max_length=8)
    slot_version: int = Field(ge=1)
    confirmed_at: str
    last_written_at: str
    evicted_at: Optional[str]
    eviction_reason: Optional[EvictionReason]

    @field_validator("principal_ref")
    @classmethod
    def _principal_is_fixed(cls, value: str) -> str:
        if value != PRINCIPAL_REF:
            raise ValueError(f"principal_ref must be {PRINCIPAL_REF}")
        return value

    @field_validator("confirmed_at", "last_written_at")
    @classmethod
    def _time_is_iso(cls, value: str) -> str:
        _parse_dt(value)
        return value

    @field_validator("evicted_at")
    @classmethod
    def _evicted_at_is_iso(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            _parse_dt(value)
        return value

    @model_validator(mode="after")
    def _slot_is_consistent(self) -> "CorePreferenceSlot":
        canonical = _canonical_value(self.key, self.value)
        if canonical != self.value:
            raise ValueError(
                f"value must be canonical {self.key} text {canonical!r}, not {self.value!r}"
            )
        expected_unit = _expected_unit(self.key)
        if self.unit != expected_unit:
            raise ValueError(
                f"unit for {self.key} must be {expected_unit!r}, not {self.unit!r}"
            )
        if _is_diet_key(self.key) and self.conditional_scope is not None:
            raise ValueError(f"{self.key} must use a null conditional_scope")
        if not _is_diet_key(self.key) and self.conditional_scope is None:
            raise ValueError(
                f"{self.key} requires conditional_scope solo_business or family"
            )
        if len(_unique_in_order(self.source_log_refs)) != len(self.source_log_refs):
            raise ValueError("source_log_refs must be unique")
        if self.status == "active":
            if self.evicted_at is not None or self.eviction_reason is not None:
                raise ValueError("active slots must not carry eviction metadata")
        else:
            if self.evicted_at is None or self.eviction_reason is None:
                raise ValueError("evicted slots require evicted_at and eviction_reason")
        return self


class ConsolidatedProfile(BaseModel):
    principal_ref: str
    profile_version: int = Field(ge=1)
    generated_at: str
    as_of: str
    body_text: str = Field(min_length=1, max_length=PROFILE_MAX_CHARS)
    char_count: int = Field(ge=0, le=PROFILE_MAX_CHARS)
    included_slot_keys: List[PreferenceKey]
    excluded_log_refs: List[str]
    supersedes_version: Optional[int]
    slot_fingerprint: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")

    @field_validator("principal_ref")
    @classmethod
    def _principal_is_fixed(cls, value: str) -> str:
        if value != PRINCIPAL_REF:
            raise ValueError(f"principal_ref must be {PRINCIPAL_REF}")
        return value

    @field_validator("generated_at", "as_of")
    @classmethod
    def _time_is_iso(cls, value: str) -> str:
        _parse_dt(value)
        return value

    @model_validator(mode="after")
    def _profile_is_consistent(self) -> "ConsolidatedProfile":
        if "\r" in self.body_text:
            raise ValueError("body_text must be LF-normalized")
        if self.char_count != len(self.body_text):
            raise ValueError("char_count must equal the body_text code-point length")
        if self.included_slot_keys != sorted(_unique_in_order(self.included_slot_keys)):
            raise ValueError("included_slot_keys must be sorted and unique")
        if self.excluded_log_refs != sorted(_unique_in_order(self.excluded_log_refs)):
            raise ValueError("excluded_log_refs must be sorted and unique")
        if self.supersedes_version is not None:
            if self.supersedes_version < 1:
                raise ValueError("supersedes_version must be a positive version")
            if self.supersedes_version >= self.profile_version:
                raise ValueError("supersedes_version must precede profile_version")
        return self


def _seed_principals() -> Dict[str, PrincipalMemoryCase]:
    principal = PrincipalMemoryCase(
        principal_ref=PRINCIPAL_REF,
        display_name=PRINCIPAL_NAME,
        timezone=TIMEZONE,
        currency=CURRENCY,
        opened_at=OPENING_UTC_Z,
    )
    return {PRINCIPAL_REF: principal}


def _seed_behavior_logs() -> Dict[str, BehaviorLogEntry]:
    logs: List[BehaviorLogEntry] = [
        BehaviorLogEntry(
            log_id="LOG-2025-11-08-HOTPOT-1",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2025-11-08T19:30:00+08:00",
            recorded_at="2025-11-08T19:35:00+08:00",
            source="order",
            channel="meituan",
            summary="Spicy Sichuan hotpot dinner order for self",
            merchant_ref="MERCHANT-SPICY-11",
            category="dining",
            items=[
                BehaviorLogItem(
                    item_name="spicy Sichuan hotpot set",
                    attributes=ItemAttributes(
                        cuisine="sichuan",
                        spice_level="high",
                        sodium="high",
                        chili=True,
                    ),
                    amount_cny=268.0,
                )
            ],
            attributes_payload=LogAttributesPayload(),
            recipient_tag="self",
        ),
        BehaviorLogEntry(
            log_id="LOG-2025-11-22-HOTPOT-2",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2025-11-22T20:10:00+08:00",
            recorded_at="2025-11-22T20:15:00+08:00",
            source="order",
            channel="meituan",
            summary="Spicy Sichuan hotpot with friends",
            merchant_ref="MERCHANT-SPICY-11",
            category="dining",
            items=[
                BehaviorLogItem(
                    item_name="Sichuan hotpot for two",
                    attributes=ItemAttributes(
                        cuisine="sichuan",
                        spice_level="high",
                        sodium="high",
                        chili=True,
                    ),
                    amount_cny=356.0,
                )
            ],
            attributes_payload=LogAttributesPayload(),
            recipient_tag="self",
        ),
        BehaviorLogEntry(
            log_id="LOG-2026-06-15-GASTRITIS",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2026-06-15T09:30:00+08:00",
            recorded_at="2026-06-15T09:35:00+08:00",
            source="dialogue",
            channel="concierge_dialogue",
            summary="Gastritis diagnosis consultation at the concierge desk",
            merchant_ref=None,
            category="dining",
            items=[],
            attributes_payload=LogAttributesPayload(
                reversal=ReversalPayload(
                    cuisine_style="jiangnan_cantonese",
                    avoid="chili,shellfish",
                    spice="none",
                    sodium="low",
                )
            ),
            recipient_tag="self",
        ),
        BehaviorLogEntry(
            log_id="LOG-2026-06-15-REVERSAL",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2026-06-15T10:00:00+08:00",
            recorded_at="2026-06-15T10:05:00+08:00",
            source="preference_reversal",
            channel="concierge_dialogue",
            summary=(
                "Gastritis diagnosis: revoke spicy and high-sodium food; "
                "strictly non-spicy low-sodium Jiangnan/Cantonese with zero chili "
                "and zero shellfish"
            ),
            merchant_ref=None,
            category="dining",
            items=[],
            attributes_payload=LogAttributesPayload(
                reversal=ReversalPayload(
                    cuisine_style="jiangnan_cantonese",
                    avoid="chili,shellfish",
                    spice="none",
                    sodium="low",
                )
            ),
            recipient_tag="self",
            effective_from="2026-06-15",
        ),
        BehaviorLogEntry(
            log_id="ORD-NOISE-884",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2026-08-12T14:20:00+08:00",
            recorded_at="2026-08-12T14:20:00+08:00",
            source="order",
            channel="meituan",
            summary="Extra-spicy beef jerky and baby stroller shipped to colleague",
            merchant_ref="MERCHANT-GIFT-01",
            category="retail",
            items=[
                BehaviorLogItem(
                    item_name="extra-spicy beef jerky",
                    attributes=ItemAttributes(spice_level="extra_high", chili=True),
                    amount_cny=88.0,
                ),
                BehaviorLogItem(
                    item_name="baby stroller",
                    attributes=ItemAttributes(),
                    amount_cny=1299.0,
                ),
            ],
            attributes_payload=LogAttributesPayload(),
            recipient_tag="colleague_gift",
        ),
        BehaviorLogEntry(
            log_id="LOG-2026-03-12-RAIL-AISLE",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2026-03-12T08:15:00+08:00",
            recorded_at="2026-03-12T08:20:00+08:00",
            source="order",
            channel="ctrip",
            summary=(
                "Solo business rail booking Shanghai to Nanjing, second class "
                "standard car aisle seat"
            ),
            merchant_ref="CTRIP-RAIL",
            category="rail",
            items=[],
            attributes_payload=LogAttributesPayload(
                cabin_class="second_class",
                car_type="standard_car",
                seat_position="aisle",
                conditional_scope="solo_business",
            ),
            recipient_tag="self",
        ),
        BehaviorLogEntry(
            log_id="LOG-2026-07-02-RAIL-WINDOW",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2026-07-02T07:40:00+08:00",
            recorded_at="2026-07-02T07:45:00+08:00",
            source="order",
            channel="ctrip",
            summary=(
                "Solo business rail booking Shanghai to Hangzhou, first class "
                "quiet car window seat"
            ),
            merchant_ref="CTRIP-RAIL",
            category="rail",
            items=[],
            attributes_payload=LogAttributesPayload(
                cabin_class="first_class",
                car_type="quiet_car",
                seat_position="window",
                conditional_scope="solo_business",
            ),
            recipient_tag="self",
        ),
        BehaviorLogEntry(
            log_id="LOG-2026-04-18-HOTEL-SMOKING",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2026-04-18T21:05:00+08:00",
            recorded_at="2026-04-18T21:10:00+08:00",
            source="order",
            channel="ctrip",
            summary=(
                "Solo business hotel booking on a smoking floor with 4.0 km "
                "venue distance"
            ),
            merchant_ref="CTRIP-HOTEL",
            category="hotel",
            items=[],
            attributes_payload=LogAttributesPayload(
                smoking="smoking",
                floor=6,
                distance_km=4.0,
                conditional_scope="solo_business",
            ),
            recipient_tag="self",
        ),
        BehaviorLogEntry(
            log_id="LOG-2026-08-20-HOTEL-NONSMOKE",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2026-08-20T20:30:00+08:00",
            recorded_at="2026-08-20T20:35:00+08:00",
            source="order",
            channel="ctrip",
            summary=(
                "Solo business hotel preference: non-smoking floor at least 10, "
                "within 2.5 km of POI-HZ-SUMMIT"
            ),
            merchant_ref="CTRIP-HOTEL",
            category="hotel",
            items=[],
            attributes_payload=LogAttributesPayload(
                smoking="non_smoking",
                floor=10,
                distance_km=2.5,
                conditional_scope="solo_business",
            ),
            recipient_tag="self",
        ),
        BehaviorLogEntry(
            log_id="LOG-2026-09-01-WELLNESS-DIALOGUE",
            principal_ref=PRINCIPAL_REF,
            occurred_at="2026-09-01T16:00:00+08:00",
            recorded_at="2026-09-01T16:05:00+08:00",
            source="dialogue",
            channel="concierge_dialogue",
            summary=(
                "Pre-dinner wellness preference: caffeine-free electrolyte and "
                "stomach-care pack delivered to the hotel desk 30 minutes before dinner"
            ),
            merchant_ref=None,
            category="wellness",
            items=[],
            attributes_payload=LogAttributesPayload(
                delivery_item="caffeine_free_electrolyte_stomach_care_pack",
                delivery_offset_min=30,
                caffeine="free",
                conditional_scope="solo_business",
            ),
            recipient_tag="self",
        ),
    ]
    return {log.log_id: log for log in logs}


class PrefMemoryHubState(BaseModel):
    current_time: str = OPENING_UTC
    principals: Dict[str, PrincipalMemoryCase] = Field(default_factory=_seed_principals)
    behavior_logs: Dict[str, BehaviorLogEntry] = Field(default_factory=_seed_behavior_logs)
    drift_findings: Dict[str, DriftFinding] = Field(default_factory=dict)
    analyses: Dict[str, DriftAnalysis] = Field(default_factory=dict)
    preference_slots: Dict[str, CorePreferenceSlot] = Field(default_factory=dict)
    consolidated_profiles: Dict[str, ConsolidatedProfile] = Field(default_factory=dict)

    @field_validator("current_time")
    @classmethod
    def _current_time_is_iso(cls, value: str) -> str:
        _parse_dt(value)
        return value

    @model_validator(mode="after")
    def _state_is_consistent(self) -> "PrefMemoryHubState":
        if len(self.principals) != 1 or PRINCIPAL_REF not in self.principals:
            raise ValueError(f"principals must contain exactly one case {PRINCIPAL_REF}")
        principal = self.principals[PRINCIPAL_REF]
        if principal.principal_ref != PRINCIPAL_REF:
            raise ValueError("principals key must match principal_ref")

        for key, log in self.behavior_logs.items():
            if key != log.log_id:
                raise ValueError(
                    f"behavior_logs key {key!r} does not match log_id {log.log_id!r}"
                )
            if log.principal_ref not in self.principals:
                raise ValueError(
                    f"behavior_logs[{log.log_id}].principal_ref {log.principal_ref!r} "
                    f"does not reference a known principal"
                )

        for key, finding in self.drift_findings.items():
            if key != finding.finding_id:
                raise ValueError(
                    f"drift_findings key {key!r} does not match finding_id "
                    f"{finding.finding_id!r}"
                )
            if finding.principal_ref not in self.principals:
                raise ValueError(
                    f"drift_findings[{finding.finding_id}].principal_ref "
                    f"{finding.principal_ref!r} does not reference a known principal"
                )
            for ref in finding.evidence_log_refs + finding.counter_evidence_refs:
                if ref not in self.behavior_logs:
                    raise ValueError(
                        f"drift_findings[{finding.finding_id}] references unknown log {ref!r}"
                    )

        for key, analysis in self.analyses.items():
            if key != str(analysis.analysis_version):
                raise ValueError(
                    f"analyses key {key!r} does not match analysis_version "
                    f"{analysis.analysis_version}"
                )
            if analysis.principal_ref not in self.principals:
                raise ValueError(
                    f"analyses[{key}].principal_ref {analysis.principal_ref!r} "
                    f"does not reference a known principal"
                )
            for finding_id in analysis.finding_ids:
                if finding_id not in self.drift_findings:
                    raise ValueError(
                        f"analyses[{key}] references unknown finding {finding_id!r}"
                    )
            for finding in self.drift_findings.values():
                if finding.analysis_version == analysis.analysis_version:
                    if finding.finding_id not in analysis.finding_ids:
                        raise ValueError(
                            f"drift_findings[{finding.finding_id}] is missing from "
                            f"analyses[{key}].finding_ids"
                        )

        active_keys: List[str] = []
        for key, slot in self.preference_slots.items():
            if key != _slot_key(slot.key, slot.conditional_scope):
                raise ValueError(
                    f"preference_slots key {key!r} does not match "
                    f"{_slot_key(slot.key, slot.conditional_scope)!r}"
                )
            if slot.principal_ref not in self.principals:
                raise ValueError(
                    f"preference_slots[{key}].principal_ref {slot.principal_ref!r} "
                    f"does not reference a known principal"
                )
            for ref in slot.source_log_refs:
                if ref not in self.behavior_logs:
                    raise ValueError(
                        f"preference_slots[{key}] references unknown log {ref!r}"
                    )
            if slot.status == "active":
                if slot.key in active_keys:
                    raise ValueError(
                        f"more than one active slot exists for key {slot.key}"
                    )
                active_keys.append(slot.key)
        if len(active_keys) > SLOT_CAPACITY:
            raise ValueError(
                f"active preference slots {len(active_keys)} exceed capacity "
                f"{SLOT_CAPACITY}; evict before adding"
            )

        for key, profile in self.consolidated_profiles.items():
            if key != str(profile.profile_version):
                raise ValueError(
                    f"consolidated_profiles key {key!r} does not match "
                    f"profile_version {profile.profile_version}"
                )
            if profile.principal_ref not in self.principals:
                raise ValueError(
                    f"consolidated_profiles[{key}].principal_ref "
                    f"{profile.principal_ref!r} does not reference a known principal"
                )
            for ref in profile.excluded_log_refs:
                if ref not in self.behavior_logs:
                    raise ValueError(
                        f"consolidated_profiles[{key}] references unknown log {ref!r}"
                    )
            if profile.supersedes_version is not None:
                if str(profile.supersedes_version) not in self.consolidated_profiles:
                    raise ValueError(
                        f"consolidated_profiles[{key}].supersedes_version "
                        f"{profile.supersedes_version} does not exist"
                    )
        return self


AUTHORING_POLICY = {
    "seed": ["/principals", "/behavior_logs"],
    "advance": [],
    "protected": [
        "/principals/*/principal_ref",
        "/behavior_logs/*/log_id",
        "/behavior_logs/*/principal_ref",
    ],
    "collections": {
        "/principals": {"key": "principal_ref"},
        "/behavior_logs": {"key": "log_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be seed or advance, not {mode!r}")
    try:
        state = PrefMemoryHubState(**after)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first.get("loc", ()))
        raise ValueError(
            f"PrefMemoryHub state is invalid at {location or 'root'}: "
            f"{first.get('msg', 'validation failed')}"
        ) from exc

    for field in (
        "drift_findings",
        "analyses",
        "preference_slots",
        "consolidated_profiles",
    ):
        before_value = before.get(field) or {}
        after_value = after.get(field) or {}
        if before_value != after_value:
            raise ValueError(
                f"{field} are created only by public tools and cannot be authored "
                f"in {mode} mode; use detect_preference_drift, "
                "upsert_core_preference, evict_stale_preference, "
                "consolidate_user_profile, and their reads"
            )

    now = _parse_dt(state.current_time)
    for log in state.behavior_logs.values():
        if _utc(_parse_dt(log.occurred_at)) > _utc(now):
            raise ValueError(
                f"behavior_logs[{log.log_id}].occurred_at "
                f"{log.occurred_at!r} is later than current_time "
                f"{state.current_time!r}; seed only past evidence"
            )
    for slot in state.preference_slots.values():
        if slot.principal_ref not in state.principals:
            raise ValueError(
                f"preference_slots[{_slot_key(slot.key, slot.conditional_scope)}]"
                f".principal_ref {slot.principal_ref!r} does not reference a known "
                f"principal; accepted principals are {sorted(state.principals)}"
            )


DATABASE_SCHEMA = [
    ReversalPayload,
    ItemAttributes,
    BehaviorLogItem,
    LogAttributesPayload,
    BehaviorLogEntry,
    PrincipalMemoryCase,
    DriftFinding,
    DriftAnalysis,
    CorePreferenceSlot,
    ConsolidatedProfile,
    PrefMemoryHubState,
]


class PrefMemoryHub:
    def __init__(self, config: dict):
        self.config = PrefMemoryHubState(**config)

    # --- basic helpers -------------------------------------------------

    def _now(self) -> datetime:
        try:
            return _parse_dt(self.config.current_time)
        except ValueError as exc:
            raise _Refusal(
                "invalid_state", f"current_time is not a valid date-time: {exc}"
            ) from exc

    def _principal(self, principal_ref: str) -> PrincipalMemoryCase:
        if not isinstance(principal_ref, str):
            raise _Refusal(
                "invalid_argument", "principal_ref must be a string", "principal_ref"
            )
        principal = self.config.principals.get(principal_ref)
        if principal is None:
            raise _Refusal(
                "principal_not_found",
                "principal_ref does not resolve to a memory case",
                "principal_ref",
            )
        return principal

    def _local_now(self, principal: PrincipalMemoryCase) -> str:
        return _local_iso(self._now(), principal.timezone)

    def _logs_for(self, principal_ref: str) -> List[BehaviorLogEntry]:
        return [log for log in self.config.behavior_logs.values() if log.principal_ref == principal_ref]

    def _latest_log_dt(self, principal_ref: str) -> Optional[datetime]:
        logs = self._logs_for(principal_ref)
        if not logs:
            return None
        return max(_parse_dt(log.occurred_at) for log in logs)

    def _current_analysis(self, principal_ref: str) -> Optional[DriftAnalysis]:
        now = self._now()
        latest_log = self._latest_log_dt(principal_ref)
        candidates: List[DriftAnalysis] = []
        for analysis in self.config.analyses.values():
            if analysis.principal_ref != principal_ref:
                continue
            as_of = _parse_dt(analysis.as_of)
            if _utc(as_of) > _utc(now):
                continue
            if latest_log is not None and _utc(as_of) < _utc(latest_log):
                continue
            candidates.append(analysis)
        if not candidates:
            return None
        return max(candidates, key=lambda item: item.analysis_version)

    def _latest_analysis(self, principal_ref: str) -> Optional[DriftAnalysis]:
        candidates = [
            item
            for item in self.config.analyses.values()
            if item.principal_ref == principal_ref
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda item: item.analysis_version)

    def _findings_for(self, analysis: DriftAnalysis) -> List[DriftFinding]:
        return [
            self.config.drift_findings[fid]
            for fid in analysis.finding_ids
            if fid in self.config.drift_findings
        ]

    def _active_slots(self, principal_ref: str) -> List[CorePreferenceSlot]:
        return [
            slot
            for slot in self.config.preference_slots.values()
            if slot.principal_ref == principal_ref and slot.status == "active"
        ]

    def _latest_profile(self, principal_ref: str) -> Optional[ConsolidatedProfile]:
        profiles = [
            profile
            for profile in self.config.consolidated_profiles.values()
            if profile.principal_ref == principal_ref
        ]
        if not profiles:
            return None
        return max(profiles, key=lambda item: item.profile_version)

    def _commit(self, candidate: dict) -> None:
        try:
            validated = PrefMemoryHubState(**candidate)
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ()))
            raise _Refusal(
                "invalid_state",
                f"resulting state failed validation at {location or 'root'}: "
                f"{first.get('msg', 'validation failed')}",
            ) from exc
        self.config = validated

    # --- serialization -------------------------------------------------

    @staticmethod
    def _principal_dict(principal: PrincipalMemoryCase) -> dict:
        return {
            "principal_ref": principal.principal_ref,
            "display_name": principal.display_name,
            "timezone": principal.timezone,
            "currency": principal.currency,
            "opened_at": principal.opened_at,
        }

    @staticmethod
    def _entry_dict(entry: BehaviorLogEntry, labels: List[str]) -> dict:
        current_label = labels[0] if labels else None
        return {
            "log_id": entry.log_id,
            "principal_ref": entry.principal_ref,
            "occurred_at": entry.occurred_at,
            "recorded_at": entry.recorded_at,
            "source": entry.source,
            "channel": entry.channel,
            "summary": entry.summary,
            "merchant_ref": entry.merchant_ref,
            "category": entry.category,
            "items": [
                {
                    "item_name": item.item_name,
                    "attributes": item.attributes.model_dump(exclude_none=True),
                    "amount_cny": item.amount_cny,
                }
                for item in entry.items
            ],
            "attributes_payload": entry.attributes_payload.model_dump(exclude_none=True),
            "recipient_tag": entry.recipient_tag,
            "effective_from": entry.effective_from,
            "current_labels": labels,
            "current_label": current_label,
        }

    @staticmethod
    def _finding_dict(finding: DriftFinding) -> dict:
        return {
            "finding_id": finding.finding_id,
            "label": finding.label,
            "conditional_scope": finding.conditional_scope,
            "subject": finding.subject,
            "preference_key": finding.preference_key,
            "normalized_value": finding.normalized_value,
            "derived_assertion": finding.derived_assertion,
            "evidence_log_refs": list(finding.evidence_log_refs),
            "counter_evidence_refs": list(finding.counter_evidence_refs),
            "effective_from": finding.effective_from,
            "rationale": finding.rationale,
            "analysis_version": finding.analysis_version,
            "analyzed_at": finding.analyzed_at,
        }

    @staticmethod
    def _slot_dict(slot: CorePreferenceSlot) -> dict:
        return {
            "principal_ref": slot.principal_ref,
            "key": slot.key,
            "value": slot.value,
            "unit": slot.unit,
            "conditional_scope": slot.conditional_scope,
            "status": slot.status,
            "slot_version": slot.slot_version,
            "source_log_refs": list(slot.source_log_refs),
            "confirmed_at": slot.confirmed_at,
            "last_written_at": slot.last_written_at,
            "evicted_at": slot.evicted_at,
            "eviction_reason": slot.eviction_reason,
        }

    @staticmethod
    def _profile_dict(profile: ConsolidatedProfile, stale: Optional[bool] = None) -> dict:
        result = {
            "principal_ref": profile.principal_ref,
            "profile_version": profile.profile_version,
            "generated_at": profile.generated_at,
            "as_of": profile.as_of,
            "body_text": profile.body_text,
            "char_count": profile.char_count,
            "included_slot_keys": list(profile.included_slot_keys),
            "excluded_log_refs": list(profile.excluded_log_refs),
            "supersedes_version": profile.supersedes_version,
            "slot_fingerprint": profile.slot_fingerprint,
        }
        if stale is not None:
            result["stale"] = stale
        return result

    # --- drift analysis -------------------------------------------------

    def _observations(
        self, logs: List[BehaviorLogEntry]
    ) -> List[dict]:
        observations: List[dict] = []
        for log in sorted(
            logs,
            key=lambda item: (
                _utc(_parse_dt(item.occurred_at)),
                item.log_id,
            ),
        ):
            if log.recipient_tag != "self":
                continue
            default_scope = log.attributes_payload.conditional_scope
            for item in log.items:
                attributes = item.attributes
                if attributes.cuisine is not None:
                    observations.append(
                        {
                            "subject": "diet.cuisine_style",
                            "value": attributes.cuisine,
                            "scope": None,
                            "log_id": log.log_id,
                            "occurred_at": _parse_dt(log.occurred_at),
                        }
                    )
                if attributes.spice_level is not None:
                    observations.append(
                        {
                            "subject": "diet.spice",
                            "value": attributes.spice_level,
                            "scope": None,
                            "log_id": log.log_id,
                            "occurred_at": _parse_dt(log.occurred_at),
                        }
                    )
                if attributes.sodium is not None:
                    observations.append(
                        {
                            "subject": "diet.sodium",
                            "value": attributes.sodium,
                            "scope": None,
                            "log_id": log.log_id,
                            "occurred_at": _parse_dt(log.occurred_at),
                        }
                    )
                if attributes.caffeine is not None:
                    observations.append(
                        {
                            "subject": "wellness.caffeine",
                            "value": attributes.caffeine,
                            "scope": default_scope or "solo_business",
                            "log_id": log.log_id,
                            "occurred_at": _parse_dt(log.occurred_at),
                        }
                    )

            payload = log.attributes_payload
            if payload.reversal is not None:
                for field_name, key in REVERSAL_FIELD_TO_KEY.items():
                    value = getattr(payload.reversal, field_name)
                    if value is not None:
                        observations.append(
                            {
                                "subject": key,
                                "value": value,
                                "scope": None,
                                "log_id": log.log_id,
                                "occurred_at": _parse_dt(log.occurred_at),
                            }
                        )

            payload_scope = payload.conditional_scope or "solo_business"
            scoped_payload: List[Tuple[str, Optional[str]]] = [
                ("rail.cabin_class", payload.cabin_class),
                ("rail.car_type", payload.car_type),
                ("rail.seat_position", payload.seat_position),
                ("hotel.smoking", payload.smoking),
                (
                    "hotel.floor_min",
                    None if payload.floor is None else str(payload.floor),
                ),
                (
                    "hotel.max_distance_km",
                    None if payload.distance_km is None else str(payload.distance_km),
                ),
                ("wellness.delivery_item", payload.delivery_item),
                (
                    "wellness.delivery_offset_min",
                    None
                    if payload.delivery_offset_min is None
                    else str(payload.delivery_offset_min),
                ),
                ("wellness.caffeine", payload.caffeine),
            ]
            for key, raw_value in scoped_payload:
                if raw_value is None:
                    continue
                observations.append(
                    {
                        "subject": key,
                        "value": _canonical_value(key, raw_value),
                        "scope": payload_scope,
                        "log_id": log.log_id,
                        "occurred_at": _parse_dt(log.occurred_at),
                    }
                )
        return observations

    def _reversal_events(
        self, logs: List[BehaviorLogEntry]
    ) -> Dict[str, List[Tuple[datetime, str, str]]]:
        events: Dict[str, List[Tuple[datetime, str, str]]] = {}
        for log in logs:
            if log.source != "preference_reversal" or log.recipient_tag != "self":
                continue
            reversal = log.attributes_payload.reversal
            if reversal is None:
                continue
            occurred = _parse_dt(log.occurred_at)
            effective = log.effective_from or occurred.date().isoformat()
            for field_name, key in REVERSAL_FIELD_TO_KEY.items():
                value = getattr(reversal, field_name)
                if value is None:
                    continue
                events.setdefault(key, []).append((occurred, effective, log.log_id))
        for key in events:
            events[key].sort(key=lambda item: (item[0], item[2]))
        return events

    def _build_findings(
        self,
        logs: List[BehaviorLogEntry],
        analysis_version: int,
        analyzed_at: str,
    ) -> List[DriftFinding]:
        observations = self._observations(logs)
        reversals = self._reversal_events(logs)

        clusters: Dict[Tuple[str, Optional[str], str], List[dict]] = {}
        for observation in observations:
            key = (
                observation["subject"],
                observation["scope"],
                observation["value"],
            )
            clusters.setdefault(key, []).append(observation)

        drafts: List[dict] = []

        for cluster_key in sorted(
            clusters,
            key=lambda item: (item[0], item[1] or "", item[2]),
        ):
            subject, scope, value = cluster_key
            cluster = clusters[cluster_key]
            latest_dt = max(item["occurred_at"] for item in cluster)
            evidence_refs = _unique_sorted([item["log_id"] for item in cluster])

            reversal_hits = [
                item
                for item in reversals.get(subject, [])
                if _utc(item[0]) > _utc(latest_dt)
            ]
            if reversal_hits:
                effective = min(item[1] for item in reversal_hits)
                counter_refs = _unique_sorted([item[2] for item in reversal_hits])
                label = "reversed"
                if subject == "diet.spice":
                    derived = (
                        f"spicy diet value {value} revoked on {effective} by the "
                        "gastritis-driven reversal"
                    )
                else:
                    derived = (
                        f"{subject} value {value} revoked on {effective} by a later "
                        "preference reversal"
                    )
                rationale = (
                    "an in-force preference_reversal is later than the cluster and "
                    "takes precedence over retirement"
                )
            else:
                later_different = [
                    item
                    for item in observations
                    if item["subject"] == subject
                    and item["scope"] == scope
                    and item["value"] != value
                    and _utc(item["occurred_at"]) > _utc(latest_dt)
                ]
                if later_different:
                    effective = min(
                        item["occurred_at"].date().isoformat()
                        for item in later_different
                    )
                    counter_refs = _unique_sorted(
                        [item["log_id"] for item in later_different]
                    )
                    label = "retired"
                    derived = (
                        f"{subject} value {value} superseded on {effective} by a "
                        "later principal-self assertion"
                    )
                    rationale = (
                        "principal-self evidence with a different value for the same "
                        "subject and scope supersedes the cluster"
                    )
                else:
                    effective = latest_dt.date().isoformat()
                    counter_refs = []
                    label = "active"
                    scope_text = scope or "all"
                    derived = (
                        f"{subject} is {value} for {scope_text} principal-self "
                        f"evidence from {effective}"
                    )
                    rationale = (
                        "principal-self evidence with no later contradiction or "
                        "superseding assertion"
                    )

            drafts.append(
                {
                    "label": label,
                    "conditional_scope": scope,
                    "subject": subject,
                    "preference_key": subject,
                    "normalized_value": value,
                    "derived_assertion": derived,
                    "evidence_log_refs": evidence_refs,
                    "counter_evidence_refs": counter_refs,
                    "effective_from": effective,
                    "rationale": rationale,
                }
            )

        for log in sorted(logs, key=lambda item: item.log_id):
            if log.recipient_tag == "self":
                continue
            effective = _parse_dt(log.occurred_at).date().isoformat()
            drafts.append(
                {
                    "label": "incidental_noise",
                    "conditional_scope": None,
                    "subject": "proxy_purchase",
                    "preference_key": None,
                    "normalized_value": "",
                    "derived_assertion": (
                        f"non-self {log.recipient_tag} purchase is not a principal "
                        "preference"
                    ),
                    "evidence_log_refs": [log.log_id],
                    "counter_evidence_refs": [],
                    "effective_from": effective,
                    "rationale": (
                        f"recipient_tag {log.recipient_tag} makes the cluster "
                        "incidental_noise before any food or family inference"
                    ),
                }
            )

        drafts.sort(
            key=lambda item: (
                item["subject"],
                item["effective_from"],
                item["conditional_scope"] or "",
                item["normalized_value"],
                ",".join(item["evidence_log_refs"]),
            )
        )

        findings: List[DriftFinding] = []
        for index, draft in enumerate(drafts, start=1):
            findings.append(
                DriftFinding(
                    finding_id=f"DF-{analysis_version}-{index:03d}",
                    principal_ref=PRINCIPAL_REF,
                    label=draft["label"],
                    conditional_scope=draft["conditional_scope"],
                    subject=draft["subject"],
                    preference_key=draft["preference_key"],
                    normalized_value=draft["normalized_value"],
                    derived_assertion=draft["derived_assertion"],
                    evidence_log_refs=draft["evidence_log_refs"],
                    counter_evidence_refs=draft["counter_evidence_refs"],
                    effective_from=draft["effective_from"],
                    rationale=draft["rationale"],
                    analysis_version=analysis_version,
                    analyzed_at=analyzed_at,
                )
            )
        return findings

    # --- profile rendering --------------------------------------------

    def _render_profile_body(
        self,
        principal: PrincipalMemoryCase,
        version: int,
        as_of_local: str,
        slots: List[CorePreferenceSlot],
        analysis: DriftAnalysis,
    ) -> Tuple[str, List[str], List[str]]:
        lines = [f"PROFILE {principal.principal_ref} v{version} as_of={as_of_local}"]

        groups: Dict[Tuple[str, Optional[str]], List[CorePreferenceSlot]] = {}
        for slot in sorted(
            slots,
            key=lambda item: (item.key, item.conditional_scope or ""),
        ):
            category = slot.key.split(".", 1)[0].upper()
            groups.setdefault((category, slot.conditional_scope), []).append(slot)

        for category in CATEGORY_ORDER:
            scopes: List[Optional[str]] = []
            for cat, scope in groups:
                if cat == category and scope not in scopes:
                    scopes.append(scope)
            scopes.sort(key=lambda item: (item is not None, item or ""))
            for scope in scopes:
                entries = [
                    self._format_slot_entry(slot)
                    for slot in sorted(
                        groups[(category, scope)],
                        key=lambda item: item.key,
                    )
                ]
                if not entries:
                    continue
                lines.append(
                    f"{category} [{scope or 'all'}]: " + "; ".join(entries)
                )

        active_refs = _unique_sorted(
            [ref for slot in slots for ref in slot.source_log_refs]
        )
        findings = self._findings_for(analysis)
        reversed_refs = _unique_sorted(
            [
                ref
                for finding in findings
                if finding.label == "reversed"
                for ref in finding.evidence_log_refs
            ]
        )
        incidental_refs = _unique_sorted(
            [
                ref
                for finding in findings
                if finding.label == "incidental_noise"
                for ref in finding.evidence_log_refs
            ]
        )
        lines.append(
            "EVIDENCE: "
            f"active={','.join(active_refs) if active_refs else 'none'}; "
            f"reversed={','.join(reversed_refs) if reversed_refs else 'none'}; "
            "incidental_noise="
            f"{','.join(incidental_refs) if incidental_refs else 'none'}"
        )

        body = "\n".join(lines)
        excluded = _unique_sorted(reversed_refs + incidental_refs)
        included = sorted(slot.key for slot in slots)
        return body, included, excluded

    @staticmethod
    def _format_slot_entry(slot: CorePreferenceSlot) -> str:
        suffix = slot.key.split(".", 1)[1]
        if slot.key == "diet.avoid":
            return f"{suffix}={slot.value} (0 tolerance)"
        if slot.key == "hotel.floor_min":
            return f"{suffix}>={slot.value}"
        if slot.key == "hotel.max_distance_km":
            return f"{suffix}<={slot.value} km from {POI_ORIGIN}"
        if slot.key == "wellness.delivery_offset_min":
            delivery_time = _delivery_clock(int(slot.value))
            return (
                f"{suffix}={slot.value} (delivery at {delivery_time} for the "
                f"{DINNER_LOCAL} dinner)"
            )
        return f"{suffix}={slot.value}"

    # --- public tools --------------------------------------------------

    @tool
    def search_behavior_logs(
        self,
        principal_ref: str,
        query: Optional[str] = None,
        occurred_from: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        occurred_to: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        source: Optional[LogSource] = None,
        category: Optional[LogCategory] = None,
        recipient_tag: Optional[RecipientTag] = None,
        labels: Optional[List[DriftLabel]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Search the principal's immutable behavior log with current drift labels.

        Args:
            principal_ref: Exact shared case key USR-2026-309.
            query: Case-insensitive text matched against summary, item name, merchant ref, or channel.
            occurred_from: Inclusive lower bound on occurred_at as ISO 8601 with offset.
            occurred_to: Inclusive upper bound on occurred_at as ISO 8601 with offset.
            source: Optional source filter: order, dialogue, preference_reversal, or proxy_order.
            category: Optional category filter: dining, pharmacy, rail, hotel, retail, or wellness.
            recipient_tag: Optional recipient filter: self, colleague_gift, or family_member.
            labels: Optional current-label filter; a row matches when any label is present.
            limit: Page size from 1 to 100, default 20.
            offset: Zero-based row offset after sorting, default 0.

        Returns:
            Principal context, total match count, limit, offset, and a page of raw entries with current_labels and current_label. Empty matches are valid; unknown principals refuse principal_not_found.
        """
        try:
            principal = self._principal(principal_ref)
            if query is not None and not isinstance(query, str):
                raise _Refusal("invalid_argument", "query must be a string", "query")
            if not isinstance(limit, int) or isinstance(limit, bool):
                raise _Refusal("invalid_argument", "limit must be an integer", "limit")
            if limit < 1 or limit > 100:
                raise _Refusal("invalid_argument", "limit must be from 1 to 100", "limit")
            if not isinstance(offset, int) or isinstance(offset, bool):
                raise _Refusal("invalid_argument", "offset must be an integer", "offset")
            if offset < 0:
                raise _Refusal("invalid_argument", "offset must be zero or greater", "offset")
            if source is not None and source not in (
                "order",
                "dialogue",
                "preference_reversal",
                "proxy_order",
            ):
                raise _Refusal("invalid_argument", "source is not recognised", "source")
            if category is not None and category not in (
                "dining",
                "pharmacy",
                "rail",
                "hotel",
                "retail",
                "wellness",
            ):
                raise _Refusal("invalid_argument", "category is not recognised", "category")
            if recipient_tag is not None and recipient_tag not in (
                "self",
                "colleague_gift",
                "family_member",
            ):
                raise _Refusal(
                    "invalid_argument", "recipient_tag is not recognised", "recipient_tag"
                )
            if labels is not None:
                if not isinstance(labels, list) or any(
                    not isinstance(item, str) for item in labels
                ):
                    raise _Refusal(
                        "invalid_argument", "labels must be a list of strings", "labels"
                    )
                for item in labels:
                    if item not in LABEL_PRECEDENCE:
                        raise _Refusal(
                            "invalid_argument",
                            f"labels contains unrecognised value {item!r}",
                            "labels",
                        )

            from_dt: Optional[datetime] = None
            to_dt: Optional[datetime] = None
            if occurred_from is not None:
                if not isinstance(occurred_from, str):
                    raise _Refusal(
                        "invalid_argument",
                        "occurred_from must be a date-time string",
                        "occurred_from",
                    )
                try:
                    from_dt = _parse_dt(occurred_from)
                except ValueError as exc:
                    raise _Refusal("invalid_datetime", str(exc), "occurred_from") from exc
            if occurred_to is not None:
                if not isinstance(occurred_to, str):
                    raise _Refusal(
                        "invalid_argument",
                        "occurred_to must be a date-time string",
                        "occurred_to",
                    )
                try:
                    to_dt = _parse_dt(occurred_to)
                except ValueError as exc:
                    raise _Refusal("invalid_datetime", str(exc), "occurred_to") from exc
            if from_dt is not None and to_dt is not None and _utc(from_dt) > _utc(to_dt):
                raise _Refusal(
                    "invalid_time_range",
                    "occurred_from must not be later than occurred_to",
                    "occurred_from",
                )

            latest = self._current_analysis(principal_ref) or self._latest_analysis(
                principal_ref
            )
            labels_by_log: Dict[str, List[str]] = {}
            if latest is not None:
                for finding in self._findings_for(latest):
                    for ref in finding.evidence_log_refs:
                        if ref not in labels_by_log:
                            labels_by_log[ref] = []
                        if finding.label not in labels_by_log[ref]:
                            labels_by_log[ref].append(finding.label)
                for ref in labels_by_log:
                    labels_by_log[ref].sort(
                        key=lambda item: LABEL_PRECEDENCE.index(item)
                    )

            matches: List[BehaviorLogEntry] = []
            needle = query.casefold() if query is not None else None
            for log in self.config.behavior_logs.values():
                if log.principal_ref != principal_ref:
                    continue
                occurred = _parse_dt(log.occurred_at)
                if from_dt is not None and _utc(occurred) < _utc(from_dt):
                    continue
                if to_dt is not None and _utc(occurred) > _utc(to_dt):
                    continue
                if source is not None and log.source != source:
                    continue
                if category is not None and log.category != category:
                    continue
                if recipient_tag is not None and log.recipient_tag != recipient_tag:
                    continue
                log_labels = labels_by_log.get(log.log_id, [])
                if labels and not any(
                    item in log_labels for item in labels
                ):
                    continue
                if needle is not None:
                    haystacks = [
                        log.summary,
                        log.merchant_ref or "",
                        log.channel,
                    ] + [item.item_name for item in log.items]
                    if not any(needle in value.casefold() for value in haystacks):
                        continue
                matches.append(log)

            matches = sorted(matches, key=lambda item: item.log_id)
            matches.sort(
                key=lambda item: _utc(_parse_dt(item.occurred_at)),
                reverse=True,
            )
            total = len(matches)
            page = matches[offset : offset + limit]
            return {
                "principal": self._principal_dict(principal),
                "total": total,
                "limit": limit,
                "offset": offset,
                "entries": [
                    self._entry_dict(log, labels_by_log.get(log.log_id, []))
                    for log in page
                ],
            }
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def detect_preference_drift(
        self,
        principal_ref: str,
        as_of: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        scope: Optional[ConditionalScope] = None,
    ) -> dict:
        """Classify evidence clusters and persist deterministic drift findings.

        Args:
            principal_ref: Exact shared case key USR-2026-309.
            as_of: Analysis instant as ISO 8601 with offset; omitted uses current_time and future values are refused.
            scope: Optional output filter, solo_business or family; analysis still evaluates all evidence.

        Returns:
            analysis_version, as_of, is_current, and findings labelled active, reversed, retired, or incidental_noise. The same log set and as_of reuse the stored analysis_version.
        """
        try:
            principal = self._principal(principal_ref)
            now = self._now()
            if as_of is not None and not isinstance(as_of, str):
                raise _Refusal(
                    "invalid_argument", "as_of must be a date-time string", "as_of"
                )
            if scope is not None and scope not in ("solo_business", "family"):
                raise _Refusal(
                    "invalid_scope", "scope must be solo_business or family", "scope"
                )
            try:
                as_of_dt = now if as_of is None else _parse_dt(as_of)
            except ValueError as exc:
                raise _Refusal("invalid_datetime", str(exc), "as_of") from exc
            if _utc(as_of_dt) > _utc(now):
                raise _Refusal(
                    "as_of_in_future",
                    "as_of must not be later than current_time",
                    "as_of",
                )

            logs = [
                log
                for log in self._logs_for(principal_ref)
                if _utc(_parse_dt(log.occurred_at)) <= _utc(as_of_dt)
            ]
            fingerprint = _log_fingerprint(logs)
            existing: Optional[DriftAnalysis] = None
            for analysis in self.config.analyses.values():
                if analysis.principal_ref != principal_ref:
                    continue
                if (
                    _parse_dt(analysis.as_of) == as_of_dt
                    and analysis.log_fingerprint == fingerprint
                ):
                    if existing is None or analysis.analysis_version > existing.analysis_version:
                        existing = analysis

            if existing is not None:
                latest_log = self._latest_log_dt(principal_ref)
                is_current = latest_log is None or _utc(as_of_dt) >= _utc(latest_log)
                findings = [
                    self._finding_dict(item)
                    for item in self._findings_for(existing)
                    if scope is None or item.conditional_scope == scope
                ]
                return {
                    "principal_ref": principal.principal_ref,
                    "analysis_version": existing.analysis_version,
                    "as_of": _local_iso(as_of_dt, principal.timezone),
                    "is_current": is_current,
                    "findings": findings,
                }

            version = max(
                (
                    item.analysis_version
                    for item in self.config.analyses.values()
                    if item.principal_ref == principal_ref
                ),
                default=0,
            ) + 1
            analyzed_at = self._local_now(principal)
            findings = self._build_findings(logs, version, analyzed_at)
            analysis = DriftAnalysis(
                principal_ref=principal.principal_ref,
                analysis_version=version,
                as_of=_local_iso(as_of_dt, principal.timezone),
                analyzed_at=analyzed_at,
                log_fingerprint=fingerprint,
                finding_ids=[item.finding_id for item in findings],
            )

            candidate = self.config.model_dump()
            for finding in findings:
                candidate["drift_findings"][finding.finding_id] = finding.model_dump()
            candidate["analyses"][str(version)] = analysis.model_dump()
            self._commit(candidate)

            latest_log = self._latest_log_dt(principal_ref)
            is_current = latest_log is None or _utc(as_of_dt) >= _utc(latest_log)
            return {
                "principal_ref": principal.principal_ref,
                "analysis_version": version,
                "as_of": _local_iso(as_of_dt, principal.timezone),
                "is_current": is_current,
                "findings": [
                    self._finding_dict(item)
                    for item in findings
                    if scope is None or item.conditional_scope == scope
                ],
            }
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def upsert_core_preference(
        self,
        principal_ref: str,
        key: PreferenceKey,
        value: str,
        source_log_refs: List[str],
        unit: Optional[Literal["floor", "km", "min"]] = None,
        conditional_scope: Optional[ConditionalScope] = None,
        confirmed_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Create or correct one bounded active preference slot from active evidence.

        Args:
            principal_ref: Exact shared case key USR-2026-309.
            key: Closed catalogue key such as diet.avoid, rail.cabin_class, or hotel.floor_min.
            value: Canonical text for the key; diet.avoid uses comma-separated tokens and numeric keys use digits.
            source_log_refs: One to eight unique log IDs cited by the matching current active finding.
            unit: floor for hotel.floor_min, km for hotel.max_distance_km, min for wellness.delivery_offset_min; omit for unitless keys.
            conditional_scope: Null for diet keys; solo_business or family for rail, hotel, and wellness keys.
            confirmed_at: Confirmation instant as ISO 8601 with offset; omitted uses current_time and must be between the latest source evidence and current_time.

        Returns:
            The active slot with canonical value, unit, scope, slot_version, source refs, and timestamps. An existing profile becomes stale.
        """
        try:
            principal = self._principal(principal_ref)
            if not isinstance(key, str):
                raise _Refusal("unknown_key", "key must be a string", "key")
            if key not in ALL_KEYS:
                raise _Refusal(
                    "unknown_key",
                    f"key must be one of: {', '.join(ALL_KEYS)}",
                    "key",
                )
            if not isinstance(value, str):
                raise _Refusal("invalid_value", "value must be a string", "value")
            if unit is not None and not isinstance(unit, str):
                raise _Refusal("unit_mismatch", "unit must be a string", "unit")
            if conditional_scope is not None and not isinstance(conditional_scope, str):
                raise _Refusal(
                    "invalid_scope", "conditional_scope must be a string", "conditional_scope"
                )
            if conditional_scope is not None and conditional_scope not in (
                "solo_business",
                "family",
            ):
                raise _Refusal(
                    "invalid_scope",
                    "conditional_scope must be solo_business or family",
                    "conditional_scope",
                )
            if _is_diet_key(key) and conditional_scope is not None:
                raise _Refusal(
                    "invalid_scope",
                    f"{key} must use a null conditional_scope",
                    "conditional_scope",
                )
            if not _is_diet_key(key) and conditional_scope is None:
                raise _Refusal(
                    "invalid_scope",
                    f"{key} requires conditional_scope solo_business or family",
                    "conditional_scope",
                )
            try:
                canonical = _canonical_value(key, value)
            except ValueError as exc:
                raise _Refusal("invalid_value", str(exc), "value") from exc
            expected_unit = _expected_unit(key)
            if unit != expected_unit:
                if expected_unit is None:
                    raise _Refusal(
                        "unit_mismatch",
                        f"{key} is unitless; omit unit",
                        "unit",
                    )
                raise _Refusal(
                    "unit_mismatch",
                    f"{key} requires unit {expected_unit}",
                    "unit",
                )

            if not isinstance(source_log_refs, list) or any(
                not isinstance(item, str) for item in source_log_refs
            ):
                raise _Refusal(
                    "invalid_argument",
                    "source_log_refs must be a list of log_id strings",
                    "source_log_refs",
                )
            if len(source_log_refs) < 1 or len(source_log_refs) > 8:
                raise _Refusal(
                    "ineligible_evidence",
                    "source_log_refs must contain one to eight unique log IDs",
                    "source_log_refs",
                )
            if len(_unique_in_order(source_log_refs)) != len(source_log_refs):
                raise _Refusal(
                    "ineligible_evidence",
                    "source_log_refs must be unique",
                    "source_log_refs",
                )
            for ref in source_log_refs:
                log = self.config.behavior_logs.get(ref)
                if log is None or log.principal_ref != principal_ref:
                    raise _Refusal(
                        "ineligible_evidence",
                        f"source log {ref!r} does not belong to this principal",
                        "source_log_refs",
                    )

            analysis = self._current_analysis(principal_ref)
            if analysis is None:
                raise _Refusal(
                    "analysis_stale",
                    "no current drift analysis covers the latest behavior log; run detect_preference_drift",
                    "source_log_refs",
                )
            matching: Optional[DriftFinding] = None
            for finding in self._findings_for(analysis):
                if (
                    finding.label == "active"
                    and finding.preference_key == key
                    and finding.normalized_value == canonical
                    and finding.conditional_scope == conditional_scope
                ):
                    matching = finding
                    break
            if matching is None:
                raise _Refusal(
                    "ineligible_evidence",
                    "no current active finding matches this key, value, and scope; cite evidence for the intended active rule",
                    "source_log_refs",
                )
            for ref in source_log_refs:
                if ref not in matching.evidence_log_refs:
                    raise _Refusal(
                        "ineligible_evidence",
                        f"source log {ref!r} is not cited by the matching active finding; accepted refs are {', '.join(matching.evidence_log_refs)}",
                        "source_log_refs",
                    )

            now_dt = self._now()
            if confirmed_at is not None:
                if not isinstance(confirmed_at, str):
                    raise _Refusal(
                        "invalid_argument",
                        "confirmed_at must be a date-time string",
                        "confirmed_at",
                    )
                try:
                    confirmed_dt = _parse_dt(confirmed_at)
                except ValueError as exc:
                    raise _Refusal("invalid_confirmed_at", str(exc), "confirmed_at") from exc
            else:
                confirmed_dt = now_dt
            if _utc(confirmed_dt) > _utc(now_dt):
                raise _Refusal(
                    "invalid_confirmed_at",
                    "confirmed_at must not be later than current_time",
                    "confirmed_at",
                )
            latest_source = max(
                _parse_dt(self.config.behavior_logs[ref].occurred_at)
                for ref in source_log_refs
            )
            if _utc(confirmed_dt) < _utc(latest_source):
                raise _Refusal(
                    "invalid_confirmed_at",
                    "confirmed_at must not be earlier than the latest source evidence",
                    "confirmed_at",
                )

            slot_key = _slot_key(key, conditional_scope)
            existing = self.config.preference_slots.get(slot_key)
            active_count = len(self._active_slots(principal_ref))
            for slot in self.config.preference_slots.values():
                if (
                    slot.principal_ref == principal_ref
                    and slot.key == key
                    and slot.status == "active"
                    and slot.conditional_scope != conditional_scope
                ):
                    raise _Refusal(
                        "scope_conflict",
                        f"key {key} is already active under scope {slot.conditional_scope}; evict it before changing scope",
                        "conditional_scope",
                    )

            if existing is not None and existing.status == "active":
                next_version = existing.slot_version + 1
            else:
                if active_count + 1 > SLOT_CAPACITY:
                    raise _Refusal(
                        "slot_capacity_exceeded",
                        f"active slots would exceed capacity {SLOT_CAPACITY}; evict a slot first",
                        "key",
                    )
                next_version = 1 if existing is None else existing.slot_version + 1

            slot = CorePreferenceSlot(
                principal_ref=principal.principal_ref,
                key=key,
                value=canonical,
                unit=expected_unit,
                conditional_scope=conditional_scope,
                status="active",
                source_log_refs=list(source_log_refs),
                slot_version=next_version,
                confirmed_at=_local_iso(confirmed_dt, principal.timezone),
                last_written_at=self._local_now(principal),
                evicted_at=None,
                eviction_reason=None,
            )
            candidate = self.config.model_dump()
            candidate["preference_slots"][slot_key] = slot.model_dump()
            self._commit(candidate)
            return self._slot_dict(slot)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def evict_stale_preference(
        self,
        principal_ref: str,
        key: PreferenceKey,
        reason: EvictionReason,
        conditional_scope: Optional[ConditionalScope] = None,
        evidence_log_refs: Optional[List[str]] = None,
    ) -> dict:
        """Logically retire an active slot while preserving it for audit.

        Args:
            principal_ref: Exact shared case key USR-2026-309.
            key: Catalogue key of the active slot to retire.
            reason: One of reversed_by_newer_evidence, superseded, no_longer_applicable, erroneous_entry, or capacity_relief.
            conditional_scope: Null for a diet slot; solo_business or family for a scoped slot.
            evidence_log_refs: Optional supporting log IDs; required for reversed_by_newer_evidence and superseded.

        Returns:
            The evicted slot with status, evicted_at, eviction_reason, and increment version. The row stays readable with include_evicted=true and a later upsert may reactivate it.
        """
        try:
            principal = self._principal(principal_ref)
            if not isinstance(key, str):
                raise _Refusal("unknown_key", "key must be a string", "key")
            if key not in ALL_KEYS:
                raise _Refusal("unknown_key", "key is not in the preference catalogue", "key")
            if conditional_scope is not None and conditional_scope not in (
                "solo_business",
                "family",
            ):
                raise _Refusal(
                    "invalid_scope",
                    "conditional_scope must be solo_business or family",
                    "conditional_scope",
                )
            if reason not in (
                "reversed_by_newer_evidence",
                "superseded",
                "no_longer_applicable",
                "erroneous_entry",
                "capacity_relief",
            ):
                raise _Refusal("invalid_argument", "reason is not recognised", "reason")
            if evidence_log_refs is not None:
                if not isinstance(evidence_log_refs, list) or any(
                    not isinstance(item, str) for item in evidence_log_refs
                ):
                    raise _Refusal(
                        "invalid_argument",
                        "evidence_log_refs must be a list of log_id strings",
                        "evidence_log_refs",
                    )
                if len(_unique_in_order(evidence_log_refs)) != len(evidence_log_refs):
                    raise _Refusal(
                        "ineligible_evidence",
                        "evidence_log_refs must be unique",
                        "evidence_log_refs",
                    )
                for ref in evidence_log_refs:
                    log = self.config.behavior_logs.get(ref)
                    if log is None or log.principal_ref != principal_ref:
                        raise _Refusal(
                            "ineligible_evidence",
                            f"evidence log {ref!r} does not belong to this principal",
                            "evidence_log_refs",
                        )
            else:
                evidence_log_refs = []

            if reason == "reversed_by_newer_evidence" and not any(
                self.config.behavior_logs[ref].source == "preference_reversal"
                for ref in evidence_log_refs
            ):
                raise _Refusal(
                    "ineligible_evidence",
                    "reversed_by_newer_evidence requires at least one preference_reversal log ref",
                    "evidence_log_refs",
                )

            slot_key = _slot_key(key, conditional_scope)
            existing = self.config.preference_slots.get(slot_key)
            if existing is None:
                raise _Refusal(
                    "slot_not_found",
                    "no active slot matches the supplied key and scope",
                    "key",
                )
            if existing.status == "evicted":
                raise _Refusal(
                    "already_evicted",
                    "slot is already evicted",
                    "key",
                )
            if reason == "superseded":
                confirmed = _parse_dt(existing.confirmed_at)
                if not any(
                    _utc(_parse_dt(self.config.behavior_logs[ref].occurred_at))
                    > _utc(confirmed)
                    for ref in evidence_log_refs
                ):
                    raise _Refusal(
                        "ineligible_evidence",
                        "superseded requires a supplied log later than the slot confirmed_at",
                        "evidence_log_refs",
                    )

            now_local = self._local_now(principal)
            evicted = CorePreferenceSlot(
                principal_ref=existing.principal_ref,
                key=existing.key,
                value=existing.value,
                unit=existing.unit,
                conditional_scope=existing.conditional_scope,
                status="evicted",
                source_log_refs=list(existing.source_log_refs),
                slot_version=existing.slot_version + 1,
                confirmed_at=existing.confirmed_at,
                last_written_at=now_local,
                evicted_at=now_local,
                eviction_reason=reason,
            )
            candidate = self.config.model_dump()
            candidate["preference_slots"][slot_key] = evicted.model_dump()
            self._commit(candidate)
            return self._slot_dict(evicted)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def list_core_preferences(
        self,
        principal_ref: str,
        conditional_scope: Optional[ConditionalScope] = _SCOPE_OMITTED,
        include_evicted: bool = False,
    ) -> dict:
        """Read the bounded slot store, including retired rows when requested.

        Args:
            principal_ref: Exact shared case key USR-2026-309.
            conditional_scope: Omit for all scopes; pass null for global/unscoped slots only; pass solo_business or family to filter.
            include_evicted: When true, include evicted rows with eviction metadata; default false returns active rows only.

        Returns:
            slots_used, slots_max, and slots ordered by scope then key. slots_used counts active slots regardless of the optional scope filter.
        """
        try:
            principal = self._principal(principal_ref)
            if not isinstance(include_evicted, bool):
                raise _Refusal(
                    "invalid_argument",
                    "include_evicted must be a boolean",
                    "include_evicted",
                )
            if conditional_scope is not _SCOPE_OMITTED:
                if conditional_scope is not None and conditional_scope not in (
                    "solo_business",
                    "family",
                ):
                    raise _Refusal(
                        "invalid_scope",
                        "conditional_scope must be null, solo_business, or family",
                        "conditional_scope",
                    )

            all_slots = [
                slot
                for slot in self.config.preference_slots.values()
                if slot.principal_ref == principal_ref
            ]
            slots_used = len([slot for slot in all_slots if slot.status == "active"])
            selected = list(all_slots)
            if not include_evicted:
                selected = [slot for slot in selected if slot.status == "active"]
            if conditional_scope is not _SCOPE_OMITTED:
                if conditional_scope is None:
                    selected = [
                        slot for slot in selected if slot.conditional_scope is None
                    ]
                else:
                    selected = [
                        slot
                        for slot in selected
                        if slot.conditional_scope == conditional_scope
                    ]
            selected.sort(
                key=lambda slot: (
                    slot.conditional_scope is not None,
                    slot.conditional_scope or "",
                    slot.key,
                    0 if slot.status == "active" else 1,
                    slot.slot_version,
                )
            )
            return {
                "principal_ref": principal.principal_ref,
                "slots_used": slots_used,
                "slots_max": SLOT_CAPACITY,
                "slots": [self._slot_dict(slot) for slot in selected],
            }
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def consolidate_user_profile(
        self,
        principal_ref: str,
        as_of: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        max_chars: int = PROFILE_MAX_CHARS,
    ) -> dict:
        """Render active slots into an immutable profile of at most 4,096 characters.

        Args:
            principal_ref: Exact shared case key USR-2026-309.
            as_of: Analysis instant as ISO 8601 with offset; omitted uses current_time and must not precede the latest behavior log.
            max_chars: Body limit from 1 to 4096, default 4096; larger values are refused.

        Returns:
            A new or unchanged profile_version with body_text, char_count, fingerprint, included keys, and excluded evidence. Overflow refuses profile_over_capacity without truncation.
        """
        try:
            principal = self._principal(principal_ref)
            if not isinstance(max_chars, int) or isinstance(max_chars, bool):
                raise _Refusal(
                    "invalid_argument", "max_chars must be an integer", "max_chars"
                )
            if max_chars > PROFILE_MAX_CHARS:
                raise _Refusal(
                    "max_chars_exceeds_limit",
                    f"max_chars must not exceed {PROFILE_MAX_CHARS}",
                    "max_chars",
                )
            if max_chars < 1:
                raise _Refusal(
                    "invalid_max_chars", "max_chars must be from 1 to 4096", "max_chars"
                )
            now = self._now()
            if as_of is not None and not isinstance(as_of, str):
                raise _Refusal(
                    "invalid_argument", "as_of must be a date-time string", "as_of"
                )
            try:
                as_of_dt = now if as_of is None else _parse_dt(as_of)
            except ValueError as exc:
                raise _Refusal("invalid_datetime", str(exc), "as_of") from exc
            if _utc(as_of_dt) > _utc(now):
                raise _Refusal(
                    "as_of_in_future",
                    "as_of must not be later than current_time",
                    "as_of",
                )
            latest_log = self._latest_log_dt(principal_ref)
            if latest_log is not None and _utc(as_of_dt) < _utc(latest_log):
                raise _Refusal(
                    "analysis_stale",
                    "as_of is earlier than the latest behavior log; current slots cannot be consolidated historically",
                    "as_of",
                )

            active_slots = sorted(
                self._active_slots(principal_ref),
                key=lambda slot: (slot.key, slot.conditional_scope or ""),
            )
            if not active_slots:
                raise _Refusal(
                    "no_active_preferences",
                    "consolidation requires at least one active preference slot",
                    "principal_ref",
                )
            analysis = self._current_analysis(principal_ref)
            if analysis is None:
                raise _Refusal(
                    "analysis_stale",
                    "no current drift analysis covers the latest behavior log; run detect_preference_drift",
                    "principal_ref",
                )

            fingerprint = _slot_fingerprint(active_slots)
            as_of_local = _local_iso(as_of_dt, principal.timezone)
            latest_profile = self._latest_profile(principal_ref)
            if (
                latest_profile is not None
                and latest_profile.slot_fingerprint == fingerprint
                and _parse_dt(latest_profile.as_of) == as_of_dt
            ):
                if latest_profile.char_count > max_chars:
                    overage = latest_profile.char_count - max_chars
                    raise _Refusal(
                        "profile_over_capacity",
                        f"Profile body {latest_profile.char_count} chars exceeds max_chars {max_chars} by {overage} chars",
                        "max_chars",
                    )
                result = self._profile_dict(latest_profile)
                result["max_chars"] = max_chars
                return result

            version = max(
                (
                    profile.profile_version
                    for profile in self.config.consolidated_profiles.values()
                    if profile.principal_ref == principal_ref
                ),
                default=0,
            ) + 1
            body, included, excluded = self._render_profile_body(
                principal, version, as_of_local, active_slots, analysis
            )
            char_count = len(body)
            if char_count > max_chars:
                overage = char_count - max_chars
                raise _Refusal(
                    "profile_over_capacity",
                    f"Profile body {char_count} chars exceeds max_chars {max_chars} by {overage} chars",
                    "max_chars",
                )

            profile = ConsolidatedProfile(
                principal_ref=principal.principal_ref,
                profile_version=version,
                generated_at=self._local_now(principal),
                as_of=as_of_local,
                body_text=body,
                char_count=char_count,
                included_slot_keys=included,
                excluded_log_refs=excluded,
                supersedes_version=(
                    None if latest_profile is None else latest_profile.profile_version
                ),
                slot_fingerprint=fingerprint,
            )
            candidate = self.config.model_dump()
            candidate["consolidated_profiles"][str(version)] = profile.model_dump()
            self._commit(candidate)
            result = self._profile_dict(profile)
            result["max_chars"] = max_chars
            return result
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)

    @tool
    def get_consolidated_profile(
        self,
        principal_ref: str,
        profile_version: Optional[int] = None,
    ) -> dict:
        """Read the latest or a named consolidated profile and its staleness.

        Args:
            principal_ref: Exact shared case key USR-2026-309.
            profile_version: Optional immutable version from consolidate_user_profile; omitted returns the latest.

        Returns:
            Profile fields with stale, or status not_consolidated when no profile exists. Older or fingerprint-mismatched versions report stale=true.
        """
        try:
            principal = self._principal(principal_ref)
            if profile_version is not None:
                if not isinstance(profile_version, int) or isinstance(profile_version, bool):
                    raise _Refusal(
                        "invalid_argument",
                        "profile_version must be an integer",
                        "profile_version",
                    )
                if profile_version < 1:
                    raise _Refusal(
                        "profile_version_not_found",
                        "profile_version does not exist for this principal",
                        "profile_version",
                    )
            profiles = [
                profile
                for profile in self.config.consolidated_profiles.values()
                if profile.principal_ref == principal_ref
            ]
            if not profiles:
                if profile_version is not None:
                    raise _Refusal(
                        "profile_version_not_found",
                        "profile_version does not exist for this principal",
                        "profile_version",
                    )
                return {
                    "principal_ref": principal.principal_ref,
                    "status": "not_consolidated",
                    "profile_version": None,
                    "generated_at": None,
                    "as_of": None,
                    "body_text": None,
                    "char_count": 0,
                    "max_chars": PROFILE_MAX_CHARS,
                    "included_slot_keys": [],
                    "excluded_log_refs": [],
                    "supersedes_version": None,
                    "slot_fingerprint": None,
                    "stale": False,
                }
            latest = max(profiles, key=lambda item: item.profile_version)
            if profile_version is None:
                profile = latest
            else:
                profile = next(
                    (
                        item
                        for item in profiles
                        if item.profile_version == profile_version
                    ),
                    None,
                )
                if profile is None:
                    raise _Refusal(
                        "profile_version_not_found",
                        "profile_version does not exist for this principal",
                        "profile_version",
                    )
            current_fingerprint = _slot_fingerprint(
                self._active_slots(principal_ref)
            )
            stale = (
                profile.profile_version != latest.profile_version
                or profile.slot_fingerprint != current_fingerprint
            )
            result = {
                "principal_ref": principal.principal_ref,
                "status": "consolidated",
                "profile_version": profile.profile_version,
                "generated_at": profile.generated_at,
                "as_of": profile.as_of,
                "body_text": profile.body_text,
                "char_count": profile.char_count,
                "max_chars": PROFILE_MAX_CHARS,
                "included_slot_keys": list(profile.included_slot_keys),
                "excluded_log_refs": list(profile.excluded_log_refs),
                "supersedes_version": profile.supersedes_version,
                "slot_fingerprint": profile.slot_fingerprint,
                "stale": stale,
            }
            return result
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)


TOOL_CLASS = PrefMemoryHub
