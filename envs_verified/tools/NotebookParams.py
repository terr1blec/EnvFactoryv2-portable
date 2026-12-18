"""NotebookParams - keyed formulation register for Halcyon Coatings Lab (project PRJ-AMBER).

Effective-dated parameter values per formulation, dated immutable amendments, dated state
transitions (ACTIVE / SUPERSEDED / WITHDRAWN) and a stable current readback that peers pin.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.utils.decorator import tool

FormulationState = Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]
ValueType = Literal["decimal", "integer"]

_DECIMAL_RE = re.compile(r"^\d+(?:\.\d+)?$")
_INTEGER_RE = re.compile(r"^\d+$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_AMENDMENT_SUFFIX_RE = re.compile(r"-(\d+)$")


# ----------------------------------------------------------------------
# canonical value / calendar / clock helpers
# ----------------------------------------------------------------------
def _canonical_value(text: str, value_type: str) -> Optional[str]:
    """Return the canonical string for a submitted value, or None when it is not acceptable."""
    if not isinstance(text, str) or not text:
        return None
    if value_type == "integer":
        if not _INTEGER_RE.match(text):
            return None
        stripped = text.lstrip("0")
        return stripped if stripped else "0"
    if not _DECIMAL_RE.match(text):
        return None
    if "." in text:
        whole, fraction = text.split(".", 1)
        fraction = fraction.rstrip("0")
    else:
        whole, fraction = text, ""
    whole = whole.lstrip("0") or "0"
    return f"{whole}.{fraction}" if fraction else whole


def _is_calendar_date(value: object) -> bool:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _is_dst_guess(day: date) -> bool:
    return _nth_sunday(day.year, 3, 2) <= day < _nth_sunday(day.year, 11, 1)


def _local_date_of(instant: datetime) -> date:
    """Local calendar date in America/Indiana/Indianapolis for a UTC instant."""
    utc = instant.astimezone(timezone.utc)
    guess = (utc - timedelta(hours=4)).date()
    if _is_dst_guess(guess):
        return guess
    return (utc - timedelta(hours=5)).date()


def _parse_instant(text: str) -> datetime:
    candidate = text.strip()
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    parsed = datetime.fromisoformat(candidate)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_z(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _check_date_field(value: Optional[str]) -> Optional[str]:
    if value is None:
        return value
    if not _is_calendar_date(value):
        raise ValueError("must be a calendar date formatted YYYY-MM-DD, e.g. 2026-06-11")
    return value


# ----------------------------------------------------------------------
# models
# ----------------------------------------------------------------------
class ParameterKeyDefinition(BaseModel):
    """Closed catalogue entry: one shared parameter key with its verbatim unit and type."""

    key: str = Field(description="Shared parameter key, e.g. pigment_load_pct.")
    unit: str = Field(description="Verbatim unit string, e.g. percent by mass.")
    value_type: ValueType = Field(description="decimal or integer; governs accepted value text.")
    display_order: int = Field(ge=1, description="1-based order used by readbacks and the fingerprint.")


class Formulation(BaseModel):
    """One formulation line of PRJ-AMBER with its state and current parameter set version."""

    formulation_code: str = Field(description="Shared identity, exactly FORM-AMBER-A or FORM-AMBER-B.")
    project_code: str = Field(description="Owning project, always PRJ-AMBER.")
    label: str = Field(description="Human display name; never used for matching.")
    swatch_code: str = Field(description="Target color swatch, e.g. Amberline 05.")
    swatch_hex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$", description="sRGB hex of the target swatch.")
    state: FormulationState = Field(description="ACTIVE, SUPERSEDED or WITHDRAWN.")
    state_effective_date: str = Field(description="Calendar date the current state took effect.")
    state_reason: str = Field(description="Reason recorded with the most recent state transition.")
    successor_code: Optional[str] = Field(default=None, description="Replacement nominated on supersession, or null.")
    supersedes_code: Optional[str] = Field(default=None, description="Formulation this line replaced, or null.")
    activation_date: Optional[str] = Field(default=None, description="Calendar date the line became usable, or null when unrecorded.")
    set_version: int = Field(ge=1, description="Current parameter set version; bumped by each accepted amendment.")
    amendment_count: int = Field(ge=0, description="Number of accepted amendments for this line.")

    @field_validator("state_effective_date")
    @classmethod
    def _validate_state_effective_date(cls, value: str) -> str:
        return _check_date_field(value)

    @field_validator("activation_date")
    @classmethod
    def _validate_activation_date(cls, value: Optional[str]) -> Optional[str]:
        return _check_date_field(value)


class ParameterValueVersion(BaseModel):
    """Immutable per-(formulation, key) value version with its unit and effective date."""

    formulation_code: str = Field(description="Owning formulation code.")
    key: str = Field(description="One of the five catalogue keys.")
    value: str = Field(description="Canonical decimal string, no trailing zeros and no unit suffix.")
    unit: str = Field(description="Verbatim unit copied from the catalogue at write time.")
    effective_date: str = Field(description="Calendar date this value takes effect.")
    recorded_at: str = Field(description="UTC instant the version was accepted.")
    amendment_ref: Optional[str] = Field(default=None, description="Amendment that produced this version, or null.")
    superseded: bool = Field(default=False, description="True for every version except the one in force.")

    @field_validator("effective_date")
    @classmethod
    def _validate_effective_date(cls, value: str) -> str:
        return _check_date_field(value)


class AmendmentChange(BaseModel):
    """One keyed previous -> new value pair inside an amendment."""

    key: str = Field(description="Catalogue parameter key.")
    previous_value: Optional[str] = Field(default=None, description="Value in force before the amendment, or null on first set.")
    new_value: str = Field(description="Canonical value recorded by the amendment.")
    unit: str = Field(description="Verbatim catalogue unit.")


class Amendment(BaseModel):
    """Immutable dated record of one all-or-nothing accepted change set."""

    amendment_ref: str = Field(description="Local reference AMD-<formulation code>-<three digit sequence>.")
    formulation_code: str = Field(description="Formulation the amendment modified.")
    effective_date: str = Field(description="Calendar date the new values take effect.")
    recorded_at: str = Field(description="UTC instant of acceptance.")
    reason: str = Field(description="Required explanation of the change.")
    changes: List[AmendmentChange] = Field(default_factory=list, description="Change set in catalogue order.")
    resulting_set_version: int = Field(ge=1, description="Formulation set version after this amendment.")
    evidence_refs: List[str] = Field(default_factory=list, description="Optional trial codes recorded as provenance only.")

    @field_validator("effective_date")
    @classmethod
    def _validate_effective_date(cls, value: str) -> str:
        return _check_date_field(value)


class FormulationStateChange(BaseModel):
    """Dated record of one formulation state transition."""

    formulation_code: str = Field(description="Formulation whose state changed.")
    from_state: FormulationState = Field(description="State before the transition.")
    to_state: FormulationState = Field(description="State after the transition.")
    effective_date: str = Field(description="Calendar date the new state takes effect.")
    recorded_at: str = Field(description="UTC instant of acceptance.")
    reason: str = Field(description="Required explanation of the transition.")
    successor_code: Optional[str] = Field(default=None, description="Replacement nominated on supersession, or null.")

    @field_validator("effective_date")
    @classmethod
    def _validate_effective_date(cls, value: str) -> str:
        return _check_date_field(value)


# ----------------------------------------------------------------------
# opening fixtures (simulator-authored where the brief fixes no value)
# ----------------------------------------------------------------------
def _seed_parameter_keys() -> Dict[str, ParameterKeyDefinition]:
    definitions = [
        ParameterKeyDefinition(key="pigment_load_pct", unit="percent by mass", value_type="decimal", display_order=1),
        ParameterKeyDefinition(key="dispersant_dosage_phr", unit="parts per hundred resin", value_type="decimal", display_order=2),
        ParameterKeyDefinition(key="cure_temp_c", unit="degrees Celsius", value_type="integer", display_order=3),
        ParameterKeyDefinition(key="cure_min", unit="minutes", value_type="integer", display_order=4),
        ParameterKeyDefinition(key="gloss_60", unit="gloss units", value_type="integer", display_order=5),
    ]
    return {definition.key: definition for definition in definitions}


def _seed_formulations() -> Dict[str, Formulation]:
    formulations = [
        Formulation(
            formulation_code="FORM-AMBER-A",
            project_code="PRJ-AMBER",
            label="Amberline baseline A",
            swatch_code="Amberline 04",
            swatch_hex="#C9822E",
            state="SUPERSEDED",
            state_effective_date="2026-04-19",
            state_reason="Amberline 04 line abandoned after orange-peel trials",
            successor_code="FORM-AMBER-B",
            supersedes_code=None,
            activation_date=None,
            set_version=1,
            amendment_count=1,
        ),
        Formulation(
            formulation_code="FORM-AMBER-B",
            project_code="PRJ-AMBER",
            label="Amberline baseline B",
            swatch_code="Amberline 05",
            swatch_hex="#C77F2A",
            state="ACTIVE",
            state_effective_date="2026-04-22",
            state_reason="replaces the superseded Amberline 04 line",
            successor_code=None,
            supersedes_code="FORM-AMBER-A",
            activation_date="2026-04-22",
            set_version=2,
            amendment_count=1,
        ),
    ]
    return {formulation.formulation_code: formulation for formulation in formulations}


def _seed_versions() -> List[ParameterValueVersion]:
    """Simulator-authored history: A frozen at its 2026-04-19 supersession, B at 2026-06-11."""
    units = {key: definition.unit for key, definition in _seed_parameter_keys().items()}
    rows: List[Tuple[str, str, str, str, str, Optional[str], bool]] = [
        # formulation, key, value, effective_date, recorded_at, amendment_ref, superseded
        ("FORM-AMBER-A", "pigment_load_pct", "16", "2026-03-02", "2026-03-02T16:10:00Z", "AMD-FORM-AMBER-A-001", False),
        ("FORM-AMBER-A", "dispersant_dosage_phr", "0.8", "2026-03-02", "2026-03-02T16:10:00Z", "AMD-FORM-AMBER-A-001", False),
        ("FORM-AMBER-A", "cure_temp_c", "140", "2026-03-02", "2026-03-02T16:10:00Z", "AMD-FORM-AMBER-A-001", False),
        ("FORM-AMBER-A", "cure_min", "30", "2026-03-02", "2026-03-02T16:10:00Z", "AMD-FORM-AMBER-A-001", False),
        ("FORM-AMBER-A", "gloss_60", "58", "2026-03-02", "2026-03-02T16:10:00Z", "AMD-FORM-AMBER-A-001", False),
        ("FORM-AMBER-B", "pigment_load_pct", "17.5", "2026-04-22", "2026-04-22T14:05:00Z", None, True),
        ("FORM-AMBER-B", "dispersant_dosage_phr", "1", "2026-04-22", "2026-04-22T14:05:00Z", None, True),
        ("FORM-AMBER-B", "cure_temp_c", "140", "2026-04-22", "2026-04-22T14:05:00Z", None, True),
        ("FORM-AMBER-B", "cure_min", "30", "2026-04-22", "2026-04-22T14:05:00Z", None, True),
        ("FORM-AMBER-B", "gloss_60", "60", "2026-04-22", "2026-04-22T14:05:00Z", None, True),
        ("FORM-AMBER-B", "pigment_load_pct", "18.5", "2026-06-11", "2026-06-11T15:20:00Z", "AMD-FORM-AMBER-B-001", False),
        ("FORM-AMBER-B", "dispersant_dosage_phr", "1.2", "2026-06-11", "2026-06-11T15:20:00Z", "AMD-FORM-AMBER-B-001", False),
        ("FORM-AMBER-B", "cure_temp_c", "145", "2026-06-11", "2026-06-11T15:20:00Z", "AMD-FORM-AMBER-B-001", False),
        ("FORM-AMBER-B", "cure_min", "25", "2026-06-11", "2026-06-11T15:20:00Z", "AMD-FORM-AMBER-B-001", False),
        ("FORM-AMBER-B", "gloss_60", "62", "2026-06-11", "2026-06-11T15:20:00Z", "AMD-FORM-AMBER-B-001", False),
    ]
    return [
        ParameterValueVersion(
            formulation_code=code,
            key=key,
            value=value,
            unit=units[key],
            effective_date=effective_date,
            recorded_at=recorded_at,
            amendment_ref=amendment_ref,
            superseded=superseded,
        )
        for code, key, value, effective_date, recorded_at, amendment_ref, superseded in rows
    ]


def _seed_amendments() -> List[Amendment]:
    units = {key: definition.unit for key, definition in _seed_parameter_keys().items()}
    first_set = [
        AmendmentChange(key="pigment_load_pct", previous_value=None, new_value="16", unit=units["pigment_load_pct"]),
        AmendmentChange(key="dispersant_dosage_phr", previous_value=None, new_value="0.8", unit=units["dispersant_dosage_phr"]),
        AmendmentChange(key="cure_temp_c", previous_value=None, new_value="140", unit=units["cure_temp_c"]),
        AmendmentChange(key="cure_min", previous_value=None, new_value="30", unit=units["cure_min"]),
        AmendmentChange(key="gloss_60", previous_value=None, new_value="58", unit=units["gloss_60"]),
    ]
    june_raise = [
        AmendmentChange(key="pigment_load_pct", previous_value="17.5", new_value="18.5", unit=units["pigment_load_pct"]),
        AmendmentChange(key="dispersant_dosage_phr", previous_value="1", new_value="1.2", unit=units["dispersant_dosage_phr"]),
        AmendmentChange(key="cure_temp_c", previous_value="140", new_value="145", unit=units["cure_temp_c"]),
        AmendmentChange(key="cure_min", previous_value="30", new_value="25", unit=units["cure_min"]),
        AmendmentChange(key="gloss_60", previous_value="60", new_value="62", unit=units["gloss_60"]),
    ]
    return [
        Amendment(
            amendment_ref="AMD-FORM-AMBER-A-001",
            formulation_code="FORM-AMBER-A",
            effective_date="2026-03-02",
            recorded_at="2026-03-02T16:10:00Z",
            reason="opening Amberline 04 parameter set for the March screening round",
            changes=first_set,
            resulting_set_version=1,
            evidence_refs=["TRL-2603-A"],
        ),
        Amendment(
            amendment_ref="AMD-FORM-AMBER-B-001",
            formulation_code="FORM-AMBER-B",
            effective_date="2026-06-11",
            recorded_at="2026-06-11T15:20:00Z",
            reason="raise cure temperature after CRACKING trial TRL-2606-C",
            changes=june_raise,
            resulting_set_version=2,
            evidence_refs=["TRL-2606-C"],
        ),
    ]


def _seed_state_changes() -> List[FormulationStateChange]:
    return [
        FormulationStateChange(
            formulation_code="FORM-AMBER-A",
            from_state="ACTIVE",
            to_state="SUPERSEDED",
            effective_date="2026-04-19",
            recorded_at="2026-04-19T16:40:00Z",
            reason="Amberline 04 line abandoned after orange-peel trials",
            successor_code="FORM-AMBER-B",
        ),
        FormulationStateChange(
            formulation_code="FORM-AMBER-B",
            from_state="ACTIVE",
            to_state="ACTIVE",
            effective_date="2026-04-22",
            recorded_at="2026-04-22T14:05:00Z",
            reason="activation of the Amberline 05 baseline",
            successor_code=None,
        ),
    ]


# ----------------------------------------------------------------------
# main state model (complete opening world)
# ----------------------------------------------------------------------
class NotebookParamsState(BaseModel):
    """Complete state of the formulation register for PRJ-AMBER."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Runtime-owned current instant.")
    formulations: Dict[str, Formulation] = Field(default_factory=_seed_formulations, description="Formulation lines keyed by formulation code.")
    parameter_keys: Dict[str, ParameterKeyDefinition] = Field(default_factory=_seed_parameter_keys, description="Closed parameter key catalogue.")
    parameter_versions: List[ParameterValueVersion] = Field(default_factory=_seed_versions, description="Immutable per-key value versions.")
    amendments: List[Amendment] = Field(default_factory=_seed_amendments, description="Immutable dated amendments.")
    state_changes: List[FormulationStateChange] = Field(default_factory=_seed_state_changes, description="Immutable dated state transitions.")


DATABASE_SCHEMA = [
    ParameterKeyDefinition,
    Formulation,
    ParameterValueVersion,
    AmendmentChange,
    Amendment,
    FormulationStateChange,
    NotebookParamsState,
]

AUTHORING_POLICY = {
    "seed": [
        "/formulations",
        "/parameter_keys",
        "/parameter_versions",
        "/amendments",
        "/state_changes",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/formulations/*/formulation_code",
        "/formulations/*/project_code",
    ],
    "collections": {},
}


# ----------------------------------------------------------------------
# authoring validation (domain invariants only; the host owns paths and clock)
# ----------------------------------------------------------------------
def _history_rows(rows: List[dict], fields: Tuple[str, ...]) -> Dict[Tuple[str, ...], dict]:
    return {tuple(str(row.get(field)) for field in fields): row for row in rows}


def _check_frozen_history(before_rows: List[dict], after_rows: List[dict], fields: Tuple[str, ...], label: str) -> None:
    after_by_identity = _history_rows(after_rows, fields)
    for identity, row in _history_rows(before_rows, fields).items():
        kept = after_by_identity.get(identity)
        if kept is None:
            raise ValueError(f"{label} row {identity} was removed; committed history may not be deleted, add a new dated row instead.")
        if kept != row:
            raise ValueError(f"{label} row {identity} was edited; committed history is immutable, add a new dated row instead.")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate links and copied values a Seed/Advance edit could break."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}; expected 'seed' or 'advance'.")
    formulations = after.get("formulations") or {}
    keys = after.get("parameter_keys") or {}
    versions = after.get("parameter_versions") or []
    amendments = after.get("amendments") or []
    state_changes = after.get("state_changes") or []

    for key, definition in keys.items():
        if definition.get("key") != key:
            raise ValueError(f"parameter_keys[{key!r}].key is {definition.get('key')!r}; the dictionary key and the field must match.")
        if not definition.get("unit"):
            raise ValueError(f"parameter_keys[{key!r}].unit must be the verbatim shared unit string.")
        if definition.get("value_type") not in ("decimal", "integer"):
            raise ValueError(f"parameter_keys[{key!r}].value_type is {definition.get('value_type')!r}; use 'decimal' or 'integer'.")

    active_by_project: Dict[str, str] = {}
    for code, row in formulations.items():
        if row.get("formulation_code") != code:
            raise ValueError(f"formulations[{code!r}].formulation_code is {row.get('formulation_code')!r}; the dictionary key and the field must match.")
        if row.get("state") not in ("ACTIVE", "SUPERSEDED", "WITHDRAWN"):
            raise ValueError(f"formulations[{code!r}].state is {row.get('state')!r}; accepted states are ACTIVE, SUPERSEDED and WITHDRAWN.")
        for field_name in ("state_effective_date", "activation_date"):
            value = row.get(field_name)
            if value is not None and not _is_calendar_date(value):
                raise ValueError(f"formulations[{code!r}].{field_name} is {value!r}; use a calendar date formatted YYYY-MM-DD or null.")
        for field_name in ("successor_code", "supersedes_code"):
            link = row.get(field_name)
            if link is not None and link not in formulations:
                raise ValueError(f"formulations[{code!r}].{field_name} is {link!r}; it must name an existing formulation of the register or be null.")
        if row.get("state") == "ACTIVE":
            project = row.get("project_code")
            if project in active_by_project:
                raise ValueError(
                    f"project {project} would have two ACTIVE formulations ({active_by_project[project]} and {code}); "
                    f"exactly zero or one ACTIVE line per project is allowed."
                )
            active_by_project[project] = code

    groups: Dict[Tuple[str, str], List[dict]] = {}
    for version in versions:
        code = version.get("formulation_code")
        key = version.get("key")
        if code not in formulations:
            raise ValueError(f"parameter_versions row {code}/{key} names no formulation record; add formulations[{code!r}] or remove the version.")
        definition = keys.get(key)
        if definition is None:
            raise ValueError(f"parameter_versions row {code}/{key} uses a key outside the closed catalogue ({', '.join(sorted(keys))}).")
        if version.get("unit") != definition.get("unit"):
            raise ValueError(
                f"parameter_versions row {code}/{key} carries unit {version.get('unit')!r}; the catalogue unit is {definition.get('unit')!r} and must be copied verbatim."
            )
        canonical = _canonical_value(str(version.get("value")), definition.get("value_type"))
        if canonical != version.get("value"):
            raise ValueError(
                f"parameter_versions row {code}/{key} value {version.get('value')!r} is not canonical; store {canonical!r} "
                f"(no trailing zeros, '.' decimal point, no unit suffix)."
            )
        if not _is_calendar_date(version.get("effective_date")):
            raise ValueError(f"parameter_versions row {code}/{key} effective_date {version.get('effective_date')!r} must be YYYY-MM-DD.")
        groups.setdefault((code, key), []).append(version)

    for (code, key), rows in groups.items():
        in_force = [row for row in rows if not row.get("superseded")]
        if len(in_force) != 1:
            raise ValueError(
                f"parameter_versions for {code}/{key} hold {len(in_force)} rows with superseded=false; exactly one version must be in force, so mark the earlier rows superseded=true."
            )

    seen_refs = set()
    for amendment in amendments:
        ref = amendment.get("amendment_ref")
        if ref in seen_refs:
            raise ValueError(f"amendments contains duplicate amendment_ref {ref!r}; each amendment reference must be unique.")
        seen_refs.add(ref)
        code = amendment.get("formulation_code")
        if code not in formulations:
            raise ValueError(f"amendments row {ref} names no formulation record; add formulations[{code!r}] or remove the amendment.")
        if not amendment.get("reason") or not str(amendment.get("reason")).strip():
            raise ValueError(f"amendments row {ref} needs a non-empty reason.")
        if not _is_calendar_date(amendment.get("effective_date")):
            raise ValueError(f"amendments row {ref} effective_date {amendment.get('effective_date')!r} must be YYYY-MM-DD.")
        for change in amendment.get("changes") or []:
            key = change.get("key")
            definition = keys.get(key)
            if definition is None:
                raise ValueError(f"amendments row {ref} changes key {key!r} outside the closed catalogue ({', '.join(sorted(keys))}).")
            if change.get("unit") != definition.get("unit"):
                raise ValueError(f"amendments row {ref} change {key} carries unit {change.get('unit')!r}; the catalogue unit is {definition.get('unit')!r}.")
            new_value = _canonical_value(str(change.get("new_value")), definition.get("value_type"))
            if new_value != change.get("new_value"):
                raise ValueError(f"amendments row {ref} change {key} new_value {change.get('new_value')!r} is not canonical; store {new_value!r}.")
            previous = change.get("previous_value")
            if previous is not None and _canonical_value(str(previous), definition.get("value_type")) != previous:
                raise ValueError(f"amendments row {ref} change {key} previous_value {previous!r} is not canonical.")

    for change in state_changes:
        code = change.get("formulation_code")
        if code not in formulations:
            raise ValueError(f"state_changes row for {code!r} names no formulation record; add formulations[{code!r}] or remove the transition.")
        for field_name in ("from_state", "to_state"):
            if change.get(field_name) not in ("ACTIVE", "SUPERSEDED", "WITHDRAWN"):
                raise ValueError(f"state_changes row {code}.{field_name} is {change.get(field_name)!r}; accepted states are ACTIVE, SUPERSEDED and WITHDRAWN.")
        successor = change.get("successor_code")
        if successor is not None:
            if successor not in formulations:
                raise ValueError(f"state_changes row {code} successor_code {successor!r} must name an existing formulation of the register.")
            if successor == code:
                raise ValueError(f"state_changes row {code} successor_code {successor!r} must differ from the formulation itself.")
            if formulations[successor].get("project_code") != formulations[code].get("project_code"):
                raise ValueError(f"state_changes row {code} successor_code {successor!r} belongs to another project; name a formulation of {formulations[code].get('project_code')}.")
        if not change.get("reason") or not str(change.get("reason")).strip():
            raise ValueError(f"state_changes row {code} needs a non-empty reason.")

    changes_by_formulation: Dict[str, List[Tuple[int, dict]]] = {}
    for index, change in enumerate(state_changes):
        changes_by_formulation.setdefault(str(change.get("formulation_code")), []).append((index, change))
    for code, row in formulations.items():
        rows = changes_by_formulation.get(code) or []
        if not rows:
            raise ValueError(
                f"formulations[{code!r}] has no state_changes row; add a dated transition whose to_state is "
                f"{row.get('state')!r} effective {row.get('state_effective_date')!r} so the line's state has dated provenance."
            )
        latest = max(
            rows,
            key=lambda item: (str(item[1].get("effective_date")), str(item[1].get("recorded_at")), item[0]),
        )[1]
        if latest.get("to_state") != row.get("state") or latest.get("effective_date") != row.get("state_effective_date"):
            raise ValueError(
                f"formulations[{code!r}] is {row.get('state')!r} effective {row.get('state_effective_date')!r}, but its latest "
                f"state_changes row is {latest.get('from_state')!r} -> {latest.get('to_state')!r} effective "
                f"{latest.get('effective_date')!r}; make the state fields and the dated transition agree."
            )
        activation = row.get("activation_date")
        if activation is not None and not any(
            change.get("to_state") == "ACTIVE" and change.get("effective_date") == activation for _, change in rows
        ):
            raise ValueError(
                f"formulations[{code!r}].activation_date is {activation!r} but no state_changes row records an ACTIVE "
                f"transition effective {activation!r}; add that dated activation row or set activation_date to null."
            )

    _check_frozen_history(before.get("amendments") or [], amendments, ("amendment_ref",), "amendments")
    _check_frozen_history(
        before.get("state_changes") or [],
        state_changes,
        ("formulation_code", "from_state", "to_state", "effective_date", "recorded_at"),
        "state_changes",
    )
    _check_frozen_history(
        before.get("parameter_versions") or [],
        versions,
        ("formulation_code", "key", "effective_date", "recorded_at", "amendment_ref"),
        "parameter_versions",
    )


# ----------------------------------------------------------------------
# environment
# ----------------------------------------------------------------------
class NotebookParams:
    """Keyed formulation register for Halcyon Coatings Lab's Amberline project."""

    def __init__(self, config: dict):
        self.config = NotebookParamsState(**config)

    # -- clock and calendar -------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_text(self) -> str:
        return _iso_z(self._now())

    def _local_date(self) -> date:
        return _local_date_of(self._now())

    @staticmethod
    def _parse_date_text(value: object) -> Optional[date]:
        if not _is_calendar_date(value):
            return None
        return date.fromisoformat(str(value))

    @staticmethod
    def _error(code: str, message: str, field: Optional[str] = None) -> dict:
        return {"success": False, "error": {"code": code, "message": message, "field": field}}

    # -- catalogue and lookups ---------------------------------------------
    def _keys_in_order(self) -> List[ParameterKeyDefinition]:
        return sorted(self.config.parameter_keys.values(), key=lambda definition: definition.display_order)

    def _version_in_force(self, formulation_code: str, key: str, evaluation_date: str) -> Optional[ParameterValueVersion]:
        candidates = [
            (index, version)
            for index, version in enumerate(self.config.parameter_versions)
            if version.formulation_code == formulation_code and version.key == key
        ]
        if not candidates:
            return None
        eligible = [
            (version.effective_date, version.recorded_at, index, version)
            for index, version in candidates
            if version.effective_date <= evaluation_date
        ]
        if eligible:
            return max(eligible, key=lambda item: (item[0], item[1], item[2]))[3]
        earliest = min(candidates, key=lambda item: (item[1].effective_date, item[1].recorded_at, item[0]))
        return earliest[1]

    def _evaluation_date(self, formulation: Formulation) -> str:
        if formulation.state == "ACTIVE":
            return self._local_date().isoformat()
        return formulation.state_effective_date

    def _latest_effective_date(self, formulation_code: str) -> Optional[str]:
        dates = [
            version.effective_date
            for version in self.config.parameter_versions
            if version.formulation_code == formulation_code
        ]
        return max(dates) if dates else None

    def _next_amendment_ref(self, formulation_code: str) -> str:
        prefix = f"AMD-{formulation_code}-"
        taken = {amendment.amendment_ref for amendment in self.config.amendments}
        highest = 0
        for amendment in self.config.amendments:
            if not amendment.amendment_ref.startswith(prefix):
                continue
            match = _AMENDMENT_SUFFIX_RE.search(amendment.amendment_ref)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = f"{prefix}{highest + 1:03d}"
        while candidate in taken:
            highest += 1
            candidate = f"{prefix}{highest + 1:03d}"
        return candidate

    @staticmethod
    def _amendment_payload(amendment: Amendment) -> dict:
        return {
            "amendment_ref": amendment.amendment_ref,
            "formulation_code": amendment.formulation_code,
            "effective_date": amendment.effective_date,
            "recorded_at": amendment.recorded_at,
            "reason": amendment.reason,
            "changes": [
                {
                    "key": change.key,
                    "previous_value": change.previous_value,
                    "new_value": change.new_value,
                    "unit": change.unit,
                }
                for change in amendment.changes
            ],
            "resulting_set_version": amendment.resulting_set_version,
            "evidence_refs": list(amendment.evidence_refs),
        }

    @staticmethod
    def _state_change_payload(change: FormulationStateChange) -> dict:
        return {
            "formulation_code": change.formulation_code,
            "from_state": change.from_state,
            "to_state": change.to_state,
            "effective_date": change.effective_date,
            "recorded_at": change.recorded_at,
            "reason": change.reason,
            "successor_code": change.successor_code,
        }

    def _readback(self, formulation: Formulation) -> dict:
        evaluation_date = self._evaluation_date(formulation)
        values: List[dict] = []
        pairs: List[str] = []
        for definition in self._keys_in_order():
            version = self._version_in_force(formulation.formulation_code, definition.key, evaluation_date)
            if version is None:
                values.append(
                    {
                        "key": definition.key,
                        "value": None,
                        "unit": definition.unit,
                        "effective_date": None,
                        "amendment_ref": None,
                    }
                )
                pairs.append(f"{definition.key}=")
            else:
                values.append(
                    {
                        "key": definition.key,
                        "value": version.value,
                        "unit": version.unit,
                        "effective_date": version.effective_date,
                        "amendment_ref": version.amendment_ref,
                    }
                )
                pairs.append(f"{definition.key}={version.value}")
        return {
            "success": True,
            "formulation_code": formulation.formulation_code,
            "project_code": formulation.project_code,
            "label": formulation.label,
            "swatch_code": formulation.swatch_code,
            "swatch_hex": formulation.swatch_hex,
            "state": formulation.state,
            "state_effective_date": formulation.state_effective_date,
            "state_reason": formulation.state_reason,
            "is_current_baseline_truth": formulation.state == "ACTIVE",
            "as_of": self._now_text(),
            "evaluation_date": evaluation_date,
            "set_version": formulation.set_version,
            "amendment_count": formulation.amendment_count,
            "latest_effective_date": self._latest_effective_date(formulation.formulation_code),
            "values": values,
            "fingerprint": "|".join(pairs),
        }

    # -- public tools -------------------------------------------------------
    @tool
    def get_parameter_keys(self) -> dict:
        """Read the closed catalogue of the five shared parameter keys for PRJ-AMBER.

        Args:
            None.

        Returns:
            dict: success flag and keys[] in declaration order, each with key, unit,
            value_type (decimal or integer) and display_order; the same order fixes
            every readback and the snapshot fingerprint string.
        """
        keys = [
            {
                "key": definition.key,
                "unit": definition.unit,
                "value_type": definition.value_type,
                "display_order": definition.display_order,
            }
            for definition in self._keys_in_order()
        ]
        if not keys:
            return self._error("InternalError", "Reference catalogue unavailable.", None)
        return {"success": True, "keys": keys}

    @tool
    def list_formulations(
        self,
        project_code: str,
        state: Optional[Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]] = None,
    ) -> dict:
        """List a project's formulation lines with their states, dates and set versions.

        Args:
            project_code (str): Project whose lines to list; the shared opening value is PRJ-AMBER.
            state (Optional[Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]]): Optional filter;
                omit to return every state, including frozen history lines.

        Returns:
            dict: success flag, project_code and formulations[] ordered by formulation_code with
            code, label, swatch, state, state_effective_date, successor/supersedes links,
            activation_date, set_version and amendment_count; an unknown project is refused
            with ProjectNotFound.
        """
        if not isinstance(project_code, str) or not project_code.strip():
            return self._error(
                "InvalidArgument",
                "project_code must be a non-empty string such as PRJ-AMBER.",
                "project_code",
            )
        known = {formulation.project_code for formulation in self.config.formulations.values()}
        if project_code not in known:
            return self._error(
                "ProjectNotFound",
                f"No formulation register exists for project {project_code}; known projects: {', '.join(sorted(known))}.",
                "project_code",
            )
        if state is not None and state not in ("ACTIVE", "SUPERSEDED", "WITHDRAWN"):
            return self._error(
                "InvalidArgument",
                f"state filter {state!r} is not accepted; omit it or use ACTIVE, SUPERSEDED or WITHDRAWN.",
                "state",
            )
        formulations = [
            formulation
            for formulation in self.config.formulations.values()
            if formulation.project_code == project_code
        ]
        if state is not None:
            formulations = [formulation for formulation in formulations if formulation.state == state]
        formulations.sort(key=lambda formulation: formulation.formulation_code)
        return {
            "success": True,
            "project_code": project_code,
            "state_filter": state,
            "formulations": [
                {
                    "formulation_code": formulation.formulation_code,
                    "label": formulation.label,
                    "swatch_code": formulation.swatch_code,
                    "swatch_hex": formulation.swatch_hex,
                    "state": formulation.state,
                    "state_effective_date": formulation.state_effective_date,
                    "state_reason": formulation.state_reason,
                    "successor_code": formulation.successor_code,
                    "supersedes_code": formulation.supersedes_code,
                    "activation_date": formulation.activation_date,
                    "set_version": formulation.set_version,
                    "amendment_count": formulation.amendment_count,
                }
                for formulation in formulations
            ],
        }

    @tool
    def get_current_parameters(self, formulation_code: str) -> dict:
        """Read one formulation's effective-dated current parameter set, stable across sessions.

        An ACTIVE line is evaluated at the current local date (America/Indiana/Indianapolis);
        a SUPERSEDED or WITHDRAWN line is frozen at its state effective date and labelled
        non-active, so frozen values cannot be read as project truth. Pure read, never writes.

        Args:
            formulation_code (str): Line to read, e.g. FORM-AMBER-B or FORM-AMBER-A; discover it
                with list_formulations.

        Returns:
            dict: formulation_code, project_code, label, swatch, state, state_effective_date,
            is_current_baseline_truth, as_of, evaluation_date, set_version, amendment_count,
            latest_effective_date, values[] with key/value/unit/effective_date/amendment_ref in
            catalogue order, and the pipe-joined fingerprint; unknown codes are refused with
            FormulationNotFound.
        """
        if not isinstance(formulation_code, str) or not formulation_code.strip():
            return self._error(
                "InvalidArgument",
                "formulation_code must be a non-empty string such as FORM-AMBER-B.",
                "formulation_code",
            )
        formulation = self.config.formulations.get(formulation_code)
        if formulation is None:
            return self._error(
                "FormulationNotFound",
                f"No formulation {formulation_code} exists in the PRJ-AMBER register; known codes: {', '.join(sorted(self.config.formulations))}.",
                "formulation_code",
            )
        return self._readback(formulation)

    @tool
    def get_amendment_history(
        self,
        formulation_code: str,
        since_date: Optional[str] = None,
        until_date: Optional[str] = None,
    ) -> dict:
        """Read a formulation's dated amendment and state-transition history, oldest first.

        Deliberately separate from the current readback: nothing purges, so superseded
        values and superseded/withdrawn lines stay readable in a later session. Pure read.

        Args:
            formulation_code (str): Line whose history to read, e.g. FORM-AMBER-B.
            since_date (Optional[str]): Inclusive lower bound on effective_date, YYYY-MM-DD.
            until_date (Optional[str]): Inclusive upper bound on effective_date, YYYY-MM-DD.

        Returns:
            dict: formulation_code, the applied window, amendments[] with amendment_ref,
            effective_date, recorded_at, reason, changes[] of key/previous_value/new_value/unit,
            resulting_set_version and evidence_refs, plus state_changes[]; an inverted window is
            refused with InvalidDateRange and unknown codes with FormulationNotFound.
        """
        if not isinstance(formulation_code, str) or not formulation_code.strip():
            return self._error(
                "InvalidArgument",
                "formulation_code must be a non-empty string such as FORM-AMBER-B.",
                "formulation_code",
            )
        formulation = self.config.formulations.get(formulation_code)
        if formulation is None:
            return self._error(
                "FormulationNotFound",
                f"No formulation {formulation_code} exists in the PRJ-AMBER register; known codes: {', '.join(sorted(self.config.formulations))}.",
                "formulation_code",
            )
        for field_name, raw in (("since_date", since_date), ("until_date", until_date)):
            if raw is None:
                continue
            if not _is_calendar_date(raw):
                return self._error(
                    "InvalidDate",
                    f"{field_name} {raw!r} is not a calendar date formatted YYYY-MM-DD, e.g. 2026-03-02.",
                    field_name,
                )
        if since_date and until_date and since_date > until_date:
            return self._error(
                "InvalidDateRange",
                f"since_date {since_date} is later than until_date {until_date}; swap the bounds or widen the window.",
                "since_date",
            )

        def in_window(effective_date: str) -> bool:
            if since_date and effective_date < since_date:
                return False
            if until_date and effective_date > until_date:
                return False
            return True

        amendments = [
            (amendment.effective_date, amendment.recorded_at, index, amendment)
            for index, amendment in enumerate(self.config.amendments)
            if amendment.formulation_code == formulation_code and in_window(amendment.effective_date)
        ]
        amendments.sort(key=lambda item: (item[0], item[1], item[2]))
        changes = [
            (change.effective_date, change.recorded_at, index, change)
            for index, change in enumerate(self.config.state_changes)
            if change.formulation_code == formulation_code and in_window(change.effective_date)
        ]
        changes.sort(key=lambda item: (item[0], item[1], item[2]))
        return {
            "success": True,
            "formulation_code": formulation_code,
            "since_date": since_date,
            "until_date": until_date,
            "amendments": [self._amendment_payload(item[3]) for item in amendments],
            "state_changes": [self._state_change_payload(item[3]) for item in changes],
        }

    @tool
    def record_parameter_amendment(
        self,
        formulation_code: str,
        effective_date: str,
        changes: List[Dict[str, str]],
        reason: str,
        evidence_refs: Optional[List[str]] = None,
    ) -> dict:
        """Record one dated, immutable, all-or-nothing amendment to an ACTIVE formulation.

        Preconditions, checked before anything is written: the line must exist and be ACTIVE
        (a SUPERSEDED or WITHDRAWN line is frozen history and must be reinstated first);
        effective_date must be YYYY-MM-DD, not later than the current local date, not earlier
        than a known activation date or than the latest effective date already recorded for the
        line; every key must be in the closed catalogue, appear once, and carry a finite value
        string; reason must be non-empty; and at least one value must actually change.
        A refusal writes nothing at all.

        Args:
            formulation_code (str): ACTIVE line to amend, e.g. FORM-AMBER-B.
            effective_date (str): Calendar date the values take effect, YYYY-MM-DD, in
                America/Indiana/Indianapolis; today is accepted, later dates are not.
            changes (List[Dict[str, str]]): One or more {"key": catalogue key, "value":
                canonical text such as "18.5" or "145" with no unit suffix} entries; keys unique.
            reason (str): Required explanation; for a correction, name the amendment corrected.
            evidence_refs (Optional[List[str]]): Optional trial codes recorded as provenance only.

        Returns:
            dict: the accepted amendment with its ref, changes (previous to new) and
            resulting_set_version, plus the formulation's new state, set_version,
            amendment_count, latest_effective_date and fingerprint; callers pin those with
            get_current_parameters.
        """
        if not isinstance(formulation_code, str) or not formulation_code.strip():
            return self._error(
                "InvalidArgument",
                "formulation_code must be a non-empty string such as FORM-AMBER-B.",
                "formulation_code",
            )
        formulation = self.config.formulations.get(formulation_code)
        if formulation is None:
            return self._error(
                "FormulationNotFound",
                f"No formulation {formulation_code} exists in the PRJ-AMBER register; known codes: {', '.join(sorted(self.config.formulations))}.",
                "formulation_code",
            )
        if formulation.state != "ACTIVE":
            return self._error(
                "FormulationNotActive",
                f"{formulation_code} is {formulation.state} effective {formulation.state_effective_date}; its values are frozen history. "
                f"Reinstate it with change_formulation_state before amending.",
                "formulation_code",
            )

        parsed_date = self._parse_date_text(effective_date)
        if parsed_date is None:
            return self._error(
                "InvalidEffectiveDate",
                "effective_date must be a calendar date formatted YYYY-MM-DD, e.g. 2026-07-20.",
                "effective_date",
            )
        local_today = self._local_date()
        if parsed_date > local_today:
            return self._error(
                "InvalidEffectiveDate",
                f"effective_date {effective_date} is later than the current local date {local_today.isoformat()}; future dating is not accepted.",
                "effective_date",
            )
        if formulation.activation_date and effective_date < formulation.activation_date:
            return self._error(
                "InvalidEffectiveDate",
                f"effective_date {effective_date} is earlier than the activation date {formulation.activation_date} of {formulation_code}.",
                "effective_date",
            )
        latest = self._latest_effective_date(formulation_code)
        if latest and effective_date < latest:
            return self._error(
                "InvalidEffectiveDate",
                f"effective_date {effective_date} is earlier than the latest recorded effective date {latest} for {formulation_code}; "
                f"amendments are forward-dated, so correct with a new amendment dated {local_today.isoformat()} naming the one being corrected.",
                "effective_date",
            )

        if not isinstance(changes, list) or not changes:
            return self._error(
                "InvalidChangeSet",
                "changes must be a non-empty list of {\"key\": ..., \"value\": ...} objects using the catalogue keys.",
                "changes",
            )
        definitions = {definition.key: definition for definition in self._keys_in_order()}
        accepted_keys = ", ".join(definition.key for definition in self._keys_in_order())
        submitted: Dict[str, str] = {}
        for entry in changes:
            if not isinstance(entry, dict):
                return self._error("InvalidChangeSet", "Each changes entry must be an object with \"key\" and \"value\".", "changes")
            if set(entry.keys()) != {"key", "value"}:
                return self._error("InvalidChangeSet", "Each changes entry must contain exactly \"key\" and \"value\".", "changes")
            key = entry["key"]
            raw_value = entry["value"]
            if not isinstance(key, str) or key not in definitions:
                return self._error(
                    "InvalidChangeSet",
                    f"Unknown parameter key {key!r}; accepted keys are {accepted_keys}. Ad-hoc keys are not supported.",
                    "changes",
                )
            if key in submitted:
                return self._error("InvalidChangeSet", f"Key {key} appears more than once in changes; submit one entry per key.", "changes")
            if not isinstance(raw_value, str):
                return self._error(
                    "InvalidParameterValue",
                    f"value for {key} must be a {definitions[key].value_type} string such as \"18.5\" or \"145\" with no unit suffix; "
                    f"resubmit it as text.",
                    "changes",
                )
            canonical = _canonical_value(raw_value, definitions[key].value_type)
            if canonical is None:
                expected = (
                    "a non-negative decimal string such as 18.5"
                    if definitions[key].value_type == "decimal"
                    else "a non-negative whole-number string such as 145"
                )
                return self._error(
                    "InvalidParameterValue",
                    f"value {raw_value!r} for {key} is not {expected} in {definitions[key].unit}; negative, non-finite and unit-suffixed values are refused.",
                    "changes",
                )
            submitted[key] = canonical

        if not isinstance(reason, str) or not reason.strip():
            return self._error("EmptyReason", "reason must be non-empty text explaining why the values change.", "reason")

        if evidence_refs is not None:
            if not isinstance(evidence_refs, list) or any(not isinstance(reference, str) for reference in evidence_refs):
                return self._error(
                    "InvalidArgument",
                    "evidence_refs must be a list of trial code strings such as TRL-2606-C, or omitted.",
                    "evidence_refs",
                )
            references = list(evidence_refs)
        else:
            references = []

        ordered_definitions = [definition for definition in self._keys_in_order() if definition.key in submitted]
        previous_values: Dict[str, Optional[str]] = {}
        differs = False
        for definition in ordered_definitions:
            in_force = self._version_in_force(formulation_code, definition.key, effective_date)
            previous = in_force.value if in_force is not None else None
            previous_values[definition.key] = previous
            if previous != submitted[definition.key]:
                differs = True
        if not differs:
            return self._error(
                "NoValueChange",
                f"Every submitted value already equals the value in force on {effective_date} for {formulation_code}; submit at least one different value.",
                "changes",
            )

        now_text = self._now_text()
        try:
            amendment = Amendment(
                amendment_ref=self._next_amendment_ref(formulation_code),
                formulation_code=formulation_code,
                effective_date=effective_date,
                recorded_at=now_text,
                reason=reason,
                changes=[
                    AmendmentChange(
                        key=definition.key,
                        previous_value=previous_values[definition.key],
                        new_value=submitted[definition.key],
                        unit=definition.unit,
                    )
                    for definition in ordered_definitions
                ],
                resulting_set_version=formulation.set_version + 1,
                evidence_refs=references,
            )
            new_versions = [
                ParameterValueVersion(
                    formulation_code=formulation_code,
                    key=definition.key,
                    value=submitted[definition.key],
                    unit=definition.unit,
                    effective_date=effective_date,
                    recorded_at=now_text,
                    amendment_ref=amendment.amendment_ref,
                    superseded=False,
                )
                for definition in ordered_definitions
            ]
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            return self._error(
                "InvalidChangeSet",
                f"The amendment could not be recorded ({first.get('loc')}: {first.get('msg', 'invalid value')}); nothing was written.",
                "changes",
            )

        for version in self.config.parameter_versions:
            if version.formulation_code == formulation_code and version.key in submitted and not version.superseded:
                version.superseded = True
        self.config.parameter_versions.extend(new_versions)
        self.config.amendments.append(amendment)
        formulation.set_version = amendment.resulting_set_version
        formulation.amendment_count = formulation.amendment_count + 1

        return {
            "success": True,
            "amendment": self._amendment_payload(amendment),
            "formulation": {
                "formulation_code": formulation.formulation_code,
                "state": formulation.state,
                "set_version": formulation.set_version,
                "amendment_count": formulation.amendment_count,
                "latest_effective_date": self._latest_effective_date(formulation_code),
                "fingerprint": self._readback(formulation)["fingerprint"],
            },
        }

    @tool
    def change_formulation_state(
        self,
        formulation_code: str,
        new_state: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"],
        effective_date: str,
        reason: str,
        successor_code: Optional[str] = None,
    ) -> dict:
        """Supersede, withdraw or reinstate a formulation line as a dated state transition.

        Allowed transitions are ACTIVE to SUPERSEDED, ACTIVE to WITHDRAWN, SUPERSEDED to
        WITHDRAWN and WITHDRAWN to ACTIVE; a superseded line returns to service through
        WITHDRAWN first. A reinstatement is refused while another line of the project is ACTIVE,
        so a baseline-less interval is a valid state. effective_date must be YYYY-MM-DD, not
        later than the current local date and not earlier than a known activation date or the
        current state effective date; reason must be non-empty. A refusal writes nothing.

        Args:
            formulation_code (str): Line whose state changes, e.g. FORM-AMBER-B or FORM-AMBER-A.
            new_state (Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]): Target state.
            effective_date (str): Calendar date the transition takes effect, YYYY-MM-DD, in
                America/Indiana/Indianapolis; today is accepted, later dates are not.
            reason (str): Required explanation of the transition, retained for later readback.
            successor_code (Optional[str]): Replacement line, accepted only when new_state is
                SUPERSEDED; never required, and omit it otherwise.

        Returns:
            dict: the accepted state_change record (from_state, to_state, effective_date,
            recorded_at, reason, successor_code) plus the formulation's resulting state,
            state_effective_date, successor_code, set_version and amendment_count; read it back
            with list_formulations and get_current_parameters.
        """
        if not isinstance(formulation_code, str) or not formulation_code.strip():
            return self._error(
                "InvalidArgument",
                "formulation_code must be a non-empty string such as FORM-AMBER-B.",
                "formulation_code",
            )
        formulation = self.config.formulations.get(formulation_code)
        if formulation is None:
            return self._error(
                "FormulationNotFound",
                f"No formulation {formulation_code} exists in the PRJ-AMBER register; known codes: {', '.join(sorted(self.config.formulations))}.",
                "formulation_code",
            )
        if new_state not in ("ACTIVE", "SUPERSEDED", "WITHDRAWN"):
            return self._error(
                "InvalidStateTransition",
                f"new_state {new_state!r} is not accepted; use ACTIVE, SUPERSEDED or WITHDRAWN.",
                "new_state",
            )
        if new_state == formulation.state:
            return self._error(
                "StateUnchanged",
                f"{formulation_code} is already {formulation.state} effective {formulation.state_effective_date}; no transition is recorded.",
                "new_state",
            )
        allowed = {
            ("ACTIVE", "SUPERSEDED"),
            ("ACTIVE", "WITHDRAWN"),
            ("SUPERSEDED", "WITHDRAWN"),
            ("WITHDRAWN", "ACTIVE"),
        }
        if (formulation.state, new_state) not in allowed:
            return self._error(
                "InvalidStateTransition",
                f"{formulation.state} to {new_state} is not accepted for {formulation_code}; accepted transitions are "
                f"ACTIVE to SUPERSEDED, ACTIVE to WITHDRAWN, SUPERSEDED to WITHDRAWN and WITHDRAWN to ACTIVE.",
                "new_state",
            )

        parsed_date = self._parse_date_text(effective_date)
        if parsed_date is None:
            return self._error(
                "InvalidEffectiveDate",
                "effective_date must be a calendar date formatted YYYY-MM-DD, e.g. 2026-07-20.",
                "effective_date",
            )
        local_today = self._local_date()
        if parsed_date > local_today:
            return self._error(
                "InvalidEffectiveDate",
                f"effective_date {effective_date} is later than the current local date {local_today.isoformat()}; future dating is not accepted.",
                "effective_date",
            )
        if formulation.activation_date and effective_date < formulation.activation_date:
            return self._error(
                "InvalidEffectiveDate",
                f"effective_date {effective_date} is earlier than the activation date {formulation.activation_date} of {formulation_code}.",
                "effective_date",
            )
        if effective_date < formulation.state_effective_date:
            return self._error(
                "InvalidEffectiveDate",
                f"effective_date {effective_date} is earlier than the current state effective date {formulation.state_effective_date} of {formulation_code}.",
                "effective_date",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._error("EmptyReason", "reason must be non-empty text explaining the transition.", "reason")

        successor = None
        if new_state == "SUPERSEDED":
            if successor_code is not None:
                if not isinstance(successor_code, str):
                    return self._error(
                        "InvalidSuccessor",
                        "successor_code must be a formulation code string such as FORM-AMBER-B, or omitted.",
                        "successor_code",
                    )
                candidate = self.config.formulations.get(successor_code)
                if candidate is None:
                    return self._error(
                        "InvalidSuccessor",
                        f"successor_code {successor_code} names no formulation; known codes: {', '.join(sorted(self.config.formulations))}.",
                        "successor_code",
                    )
                if successor_code == formulation_code:
                    return self._error(
                        "InvalidSuccessor",
                        "successor_code must name a different formulation than the one being superseded.",
                        "successor_code",
                    )
                if candidate.project_code != formulation.project_code:
                    return self._error(
                        "InvalidSuccessor",
                        f"successor_code {successor_code} belongs to project {candidate.project_code}; name a formulation of {formulation.project_code}.",
                        "successor_code",
                    )
                successor = successor_code
        elif successor_code is not None:
            return self._error(
                "InvalidSuccessor",
                f"successor_code may only be supplied when new_state is SUPERSEDED; {formulation_code} is moving to {new_state}.",
                "successor_code",
            )

        if new_state == "ACTIVE":
            for other in self.config.formulations.values():
                if other.formulation_code == formulation_code:
                    continue
                if other.project_code == formulation.project_code and other.state == "ACTIVE":
                    return self._error(
                        "ActiveFormulationExists",
                        f"{other.formulation_code} is ACTIVE in {formulation.project_code}; supersede or withdraw it before reinstating {formulation_code}, "
                        f"a baseline-less interval is permitted.",
                        "formulation_code",
                    )

        try:
            state_change = FormulationStateChange(
                formulation_code=formulation_code,
                from_state=formulation.state,
                to_state=new_state,
                effective_date=effective_date,
                recorded_at=self._now_text(),
                reason=reason,
                successor_code=successor,
            )
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            return self._error(
                "InvalidStateTransition",
                f"The transition could not be recorded ({first.get('loc')}: {first.get('msg', 'invalid value')}); nothing was written.",
                "new_state",
            )

        self.config.state_changes.append(state_change)
        formulation.state = new_state
        formulation.state_effective_date = effective_date
        formulation.state_reason = reason
        formulation.successor_code = successor
        if successor is not None:
            replaced = self.config.formulations[successor]
            if replaced.supersedes_code is None:
                replaced.supersedes_code = formulation_code

        return {
            "success": True,
            "state_change": self._state_change_payload(state_change),
            "formulation": {
                "formulation_code": formulation.formulation_code,
                "state": formulation.state,
                "state_effective_date": formulation.state_effective_date,
                "state_reason": formulation.state_reason,
                "successor_code": formulation.successor_code,
                "supersedes_code": formulation.supersedes_code,
                "set_version": formulation.set_version,
                "amendment_count": formulation.amendment_count,
            },
        }


TOOL_CLASS = NotebookParams
