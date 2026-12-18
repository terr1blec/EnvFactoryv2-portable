"""GrantRules: Northbridge Research Institute award-specific limit register.

Read-only, effective-dated register of category caps, receipt thresholds,
restriction flags and prior-approval catalogs for award AF-2026-0417,
resolved by the America/New_York expense date of each cost.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from src.utils.decorator import tool


CATEGORY_CATALOG: List[str] = ["Travel", "Lab Supplies", "Conference Registration"]

CategoryName = Literal["Travel", "Lab Supplies", "Conference Registration"]

CapUnitBasis = Literal["PER_ATTENDEE", "PER_TRIP", "PER_DAY", "PER_ITEM", "NONE"]

OverCapTreatment = Literal["EXCLUDE_WHOLE_LINE", "ALLOW_TO_CAP", "NONE"]


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class CategoryRule(BaseModel):
    """Per-category limit entry nested inside one published rule set version."""

    category: CategoryName = Field(
        description="Exact claim-category string; matched exactly, never case-insensitively."
    )
    cap_amount: Optional[float] = Field(
        description="Category cap in USD to the cent; null means no register cap (never 0.00)."
    )
    cap_unit_basis: CapUnitBasis = Field(
        description="Unit the cap is counted in; NONE when cap_amount is null."
    )
    cap_unit_label: Optional[str] = Field(
        description="Display label such as 'per attendee'; null when the basis is NONE."
    )
    receipt_threshold_amount: Optional[float] = Field(
        description="Per-line USD amount at or above which documentary evidence is required."
    )
    receipt_threshold_basis: str = Field(
        description="Short substantiation rule behind the receipt threshold."
    )
    requires_prior_approval: bool = Field(
        description="Whether the category needs prior written approval in this version."
    )
    restricted: bool = Field(description="Whether the category is restricted in this version.")
    restriction_note: Optional[str] = Field(
        description="Explanation of the restriction; null when restricted is false."
    )
    over_cap_treatment: OverCapTreatment = Field(
        description="EXCLUDE_WHOLE_LINE, ALLOW_TO_CAP, or NONE where the category has no cap."
    )
    basis_citations: List[str] = Field(description="Ordered citation strings for the rule.")


class RestrictedCostClass(BaseModel):
    """Version-scoped reference catalog entry; a cost class, never a claim category."""

    class_name: str = Field(description="Cost-class name such as 'Entertainment'.")
    treatment: Literal["UNALLOWABLE", "RESTRICTED_WITH_APPROVAL"] = Field(
        description="How the version treats the cost class."
    )
    basis_citation: str = Field(description="Rule citation for the treatment.")


class PriorApprovalItem(BaseModel):
    """Version-scoped catalog entry for costs that need prior written approval."""

    item: str = Field(description="Name of the cost item requiring prior approval.")
    condition: str = Field(description="Condition under which approval is required.")
    basis_citation: str = Field(description="Rule citation for the approval requirement.")


class AwardRuleSetVersion(BaseModel):
    """Published, immutable award-term limit set for one effective window."""

    rule_set_id: str = Field(description="Stable published-version identifier such as RS-2026-01.")
    award_id: str = Field(description="Award the version governs, e.g. AF-2026-0417.")
    version_label: str = Field(description="Human label of the publishing instrument.")
    effective_from: str = Field(description="First expense date governed, inclusive, YYYY-MM-DD.")
    effective_to: Optional[str] = Field(
        description="Last expense date governed, inclusive, YYYY-MM-DD; null means open-ended."
    )
    authority: str = Field(description="Creating instrument and its date.")
    supersedes_rule_set_id: Optional[str] = Field(
        description="Predecessor version replaced by this one; null for the earliest version."
    )
    published_at: str = Field(description="Publication date of the version, YYYY-MM-DD.")
    category_rules: List[CategoryRule] = Field(
        description="One rule per claim category carried by this version."
    )
    restricted_cost_classes: List[RestrictedCostClass] = Field(
        description="Restricted or unallowable cost classes carried by this version."
    )
    prior_approval_items: List[PriorApprovalItem] = Field(
        description="Prior-approval catalog carried by this version."
    )


class Award(BaseModel):
    """Registered sponsored award whose terms the register answers for."""

    award_id: str = Field(description="Award identifier, e.g. AF-2026-0417.")
    sponsor: str = Field(description="Sponsoring organization.")
    award_title: str = Field(description="Award title as registered.")
    period_start: str = Field(description="First day of the award period of performance, YYYY-MM-DD.")
    period_end: str = Field(description="Last day of the award period of performance, YYYY-MM-DD.")
    time_zone: str = Field(description="Business time zone used to date this award's expenses.")
    category_catalog: List[CategoryName] = Field(
        description="Closed claim-category catalog for the award."
    )


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _receipt_basis() -> str:
    return (
        "Lodging receipts required regardless of amount; other expenses of USD 75.00 or "
        "more (Treas. Reg. 1.274-5(c); IRS Pub. 463); records retained under 2 CFR 200.334."
    )


def _category_rule(
    category: str,
    cap_amount: Optional[float],
    cap_unit_basis: str,
    cap_unit_label: Optional[str],
    over_cap_treatment: str,
    basis_citations: List[str],
) -> CategoryRule:
    return CategoryRule(
        category=category,
        cap_amount=cap_amount,
        cap_unit_basis=cap_unit_basis,
        cap_unit_label=cap_unit_label,
        receipt_threshold_amount=75.0,
        receipt_threshold_basis=_receipt_basis(),
        requires_prior_approval=False,
        restricted=False,
        restriction_note=None,
        over_cap_treatment=over_cap_treatment,
        basis_citations=basis_citations,
    )


def _category_rules(conference_cap: float, conference_authority: str) -> List[CategoryRule]:
    return [
        _category_rule(
            "Travel",
            None,
            "NONE",
            None,
            "NONE",
            ["2 CFR 200.475", "2 CFR 200.404", "2 CFR 200.405"],
        ),
        _category_rule(
            "Lab Supplies",
            None,
            "NONE",
            None,
            "NONE",
            ["2 CFR 200.403", "2 CFR 200.404", "2 CFR 200.405"],
        ),
        _category_rule(
            "Conference Registration",
            conference_cap,
            "PER_ATTENDEE",
            "per attendee",
            "EXCLUDE_WHOLE_LINE",
            ["2 CFR 200.475", "2 CFR 200.432", conference_authority],
        ),
    ]


def _restricted_classes() -> List[RestrictedCostClass]:
    return [
        RestrictedCostClass(
            class_name="Alcoholic beverages",
            treatment="UNALLOWABLE",
            basis_citation="2 CFR 200.423",
        ),
        RestrictedCostClass(
            class_name="Entertainment",
            treatment="UNALLOWABLE",
            basis_citation="2 CFR 200.438",
        ),
    ]


def _opening_awards() -> Dict[str, Award]:
    award = Award(
        award_id="AF-2026-0417",
        sponsor="Alder Science Foundation",
        award_title=(
            "Alder Science Foundation Materials Science Research Program "
            "(Dr. Maya Chen, Materials Science)"
        ),
        period_start="2025-07-01",
        period_end="2027-06-30",
        time_zone="America/New_York",
        category_catalog=["Travel", "Lab Supplies", "Conference Registration"],
    )
    return {award.award_id: award}


def _opening_rule_sets() -> Dict[str, AwardRuleSetVersion]:
    versions = [
        AwardRuleSetVersion(
            rule_set_id="RS-2025-01",
            award_id="AF-2026-0417",
            version_label="Award letter",
            effective_from="2025-07-01",
            effective_to="2025-12-31",
            authority="Award letter, Terms of Cost Allowability, 2025-05-12",
            supersedes_rule_set_id=None,
            published_at="2025-05-12",
            category_rules=_category_rules(
                500.00, "Award letter, Terms of Cost Allowability, 2025-05-12"
            ),
            restricted_cost_classes=_restricted_classes(),
            prior_approval_items=[],
        ),
        AwardRuleSetVersion(
            rule_set_id="RS-2026-01",
            award_id="AF-2026-0417",
            version_label="Amendment 1",
            effective_from="2026-01-01",
            effective_to="2026-06-30",
            authority="Award amendment 1, 2025-12-08",
            supersedes_rule_set_id="RS-2025-01",
            published_at="2025-12-08",
            category_rules=_category_rules(650.00, "Award amendment 1, 2025-12-08"),
            restricted_cost_classes=_restricted_classes(),
            prior_approval_items=[],
        ),
        AwardRuleSetVersion(
            rule_set_id="RS-2026-02",
            award_id="AF-2026-0417",
            version_label="Amendment 2",
            effective_from="2026-07-01",
            effective_to="2027-06-30",
            authority="Award amendment 2, 2026-06-15",
            supersedes_rule_set_id="RS-2026-01",
            published_at="2026-06-15",
            category_rules=_category_rules(900.00, "Award amendment 2, 2026-06-15"),
            restricted_cost_classes=_restricted_classes(),
            prior_approval_items=[],
        ),
    ]
    return {version.rule_set_id: version for version in versions}


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _parse_iso_date(value: object) -> Optional[date]:
    """Parse a strict YYYY-MM-DD business date; unpadded or week forms are rejected."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _local_date(instant: str, time_zone: str) -> date:
    moment = datetime.fromisoformat(instant)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo("UTC"))
    try:
        zone = ZoneInfo(time_zone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    return moment.astimezone(zone).date()


def _status_of(version: AwardRuleSetVersion, today: date) -> str:
    start = date.fromisoformat(version.effective_from)
    end = date.fromisoformat(version.effective_to) if version.effective_to else None
    if today < start:
        return "SCHEDULED"
    if end is None or today <= end:
        return "EFFECTIVE"
    return "SUPERSEDED"


def _version_summary(version: AwardRuleSetVersion, today: date) -> dict:
    return {
        "rule_set_id": version.rule_set_id,
        "version_label": version.version_label,
        "effective_from": version.effective_from,
        "effective_to": version.effective_to,
        "status": _status_of(version, today),
        "authority": version.authority,
        "supersedes_rule_set_id": version.supersedes_rule_set_id,
        "published_at": version.published_at,
    }


def _version_payload(version: AwardRuleSetVersion, today: date) -> dict:
    payload = version.model_dump()
    payload["status"] = _status_of(version, today)
    return payload


def _cap_total(cap_amount: Optional[float], unit_quantity: int) -> Optional[float]:
    if cap_amount is None:
        return None
    total = Decimal(str(cap_amount)) * Decimal(unit_quantity)
    return float(total.quantize(Decimal("0.01")))


# ---------------------------------------------------------------------------
# Authoring policy and validator
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/awards", "/rule_sets"],
    "advance": [],
    "protected": [
        "/awards/*/award_id",
        "/rule_sets/*/rule_set_id",
        "/rule_sets/*/award_id",
        "/rule_sets/*/effective_from",
        "/rule_sets/*/effective_to",
        "/rule_sets/*/authority",
        "/rule_sets/*/published_at",
        "/rule_sets/*/supersedes_rule_set_id",
        "/rule_sets/*/category_rules",
    ],
    "collections": {
        "/awards": {"key": "award_id"},
        "/rule_sets": {"key": "rule_set_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject seeded register data that breaks a published-version invariant."""
    awards = after.get("awards") or {}
    rule_sets = after.get("rule_sets") or {}
    before_rule_sets = before.get("rule_sets") or {}

    for key, award in awards.items():
        if award.get("award_id") != key:
            raise ValueError(
                f"Award stored under '{key}' has award_id '{award.get('award_id')}'; the key "
                f"must equal the award_id (accepted value: '{key}')."
            )
        start = award.get("period_start")
        end = award.get("period_end")
        if _parse_iso_date(start) is None or _parse_iso_date(end) is None:
            raise ValueError(
                f"Award '{key}' field period_start/period_end must be YYYY-MM-DD business "
                f"dates (received {start!r} and {end!r})."
            )
        if start > end:
            raise ValueError(
                f"Award '{key}' field period_end must not precede period_start "
                f"({start} > {end})."
            )
        catalog = list(award.get("category_catalog") or [])
        if sorted(catalog) != sorted(CATEGORY_CATALOG):
            raise ValueError(
                f"Award '{key}' field category_catalog must list exactly "
                f"{', '.join(CATEGORY_CATALOG)}."
            )

    for key, rule_set in rule_sets.items():
        if rule_set.get("rule_set_id") != key:
            raise ValueError(
                f"Rule set stored under '{key}' has rule_set_id "
                f"'{rule_set.get('rule_set_id')}'; the key must equal the rule_set_id."
            )
        award_id = rule_set.get("award_id")
        if award_id not in awards:
            raise ValueError(
                f"Rule set '{key}' field award_id '{award_id}' is not a registered award; "
                f"accepted awards: {', '.join(sorted(awards)) or 'none'}."
            )
        start = _parse_iso_date(rule_set.get("effective_from"))
        end_raw = rule_set.get("effective_to")
        end = _parse_iso_date(end_raw) if end_raw is not None else None
        if start is None or (end_raw is not None and end is None):
            raise ValueError(
                f"Rule set '{key}' field effective_from/effective_to must be YYYY-MM-DD "
                f"business dates or null (effective_to null means open-ended)."
            )
        if end is not None and end < start:
            raise ValueError(
                f"Rule set '{key}' field effective_to {end_raw} precedes effective_from "
                f"{rule_set.get('effective_from')}."
            )
        if _parse_iso_date(rule_set.get("published_at")) is None:
            raise ValueError(
                f"Rule set '{key}' field published_at "
                f"{rule_set.get('published_at')!r} must be a YYYY-MM-DD date."
            )
        predecessor = rule_set.get("supersedes_rule_set_id")
        if predecessor is not None:
            if predecessor == key or predecessor not in rule_sets:
                raise ValueError(
                    f"Rule set '{key}' field supersedes_rule_set_id '{predecessor}' must name "
                    f"an existing predecessor version other than itself; accepted values: "
                    f"{', '.join(sorted(k for k in rule_sets if k != key)) or 'null'}."
                )
        seen_categories: List[str] = []
        for rule in rule_set.get("category_rules") or []:
            category = rule.get("category")
            if category not in CATEGORY_CATALOG:
                raise ValueError(
                    f"Rule set '{key}' field category_rules.category '{category}' is not a "
                    f"claim category; accepted values: {', '.join(CATEGORY_CATALOG)}."
                )
            if category in seen_categories:
                raise ValueError(
                    f"Rule set '{key}' carries category '{category}' more than once; each "
                    f"category may appear once per version."
                )
            seen_categories.append(category)
            cap = rule.get("cap_amount")
            basis = rule.get("cap_unit_basis")
            label = rule.get("cap_unit_label")
            treatment = rule.get("over_cap_treatment")
            if cap is None:
                if basis != "NONE" or treatment != "NONE" or label is not None:
                    raise ValueError(
                        f"Rule set '{key}' category '{category}' has cap_amount null (no cap), "
                        f"so cap_unit_basis and over_cap_treatment must be NONE and "
                        f"cap_unit_label null; received basis {basis!r}, treatment "
                        f"{treatment!r}, label {label!r}."
                    )
            elif basis == "NONE" or not label or treatment not in (
                "EXCLUDE_WHOLE_LINE",
                "ALLOW_TO_CAP",
            ):
                raise ValueError(
                    f"Rule set '{key}' category '{category}' has cap_amount {cap!r} and needs "
                    f"a unit basis other than NONE, a cap_unit_label and an over_cap_treatment "
                    f"of EXCLUDE_WHOLE_LINE or ALLOW_TO_CAP."
                )
        missing = [c for c in CATEGORY_CATALOG if c not in seen_categories]
        if missing:
            raise ValueError(
                f"Rule set '{key}' field category_rules must carry every claim category; "
                f"missing: {', '.join(missing)}."
            )
        for restricted in rule_set.get("restricted_cost_classes") or []:
            name = restricted.get("class_name")
            if name in CATEGORY_CATALOG:
                raise ValueError(
                    f"Rule set '{key}' field restricted_cost_classes.class_name '{name}' is a "
                    f"claim category; restricted cost classes must not be claim categories."
                )

    by_award: Dict[str, List[dict]] = {}
    for rule_set in rule_sets.values():
        by_award.setdefault(rule_set.get("award_id"), []).append(rule_set)
    for award_id, versions in by_award.items():
        ordered = sorted(versions, key=lambda v: (v.get("effective_from") or "", v.get("rule_set_id") or ""))
        for earlier, later in zip(ordered, ordered[1:]):
            earlier_end = earlier.get("effective_to")
            if earlier_end is None or (later.get("effective_from") or "") <= earlier_end:
                raise ValueError(
                    f"Rule sets '{earlier.get('rule_set_id')}' and '{later.get('rule_set_id')}' "
                    f"for award '{award_id}' overlap; effective_to of the earlier version must "
                    f"be the last date it governs and a successor must start the next day."
                )

    for key, older in before_rule_sets.items():
        if key not in rule_sets:
            raise ValueError(
                f"Published rule set '{key}' cannot be removed; publish a forward-dated "
                f"successor and leave the committed version in place."
            )
        if rule_sets[key] != older:
            raise ValueError(
                f"Rule set '{key}' is published and immutable; restore its committed fields "
                f"(effective window, authority, category caps, treatment) and record any term "
                f"change as a new forward-dated successor version."
            )


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------


class MainModel(BaseModel):
    """Complete GrantRules register state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant in ISO-8601; used only to label version status.",
    )
    time_zone: str = Field(
        default="America/New_York",
        description="Default business time zone used to date expenses.",
    )
    awards: Dict[str, Award] = Field(
        default_factory=_opening_awards,
        description="Registered sponsored awards keyed by award_id.",
    )
    rule_sets: Dict[str, AwardRuleSetVersion] = Field(
        default_factory=_opening_rule_sets,
        description="Published rule set versions keyed by rule_set_id.",
    )


DATABASE_SCHEMA = [CategoryRule, RestrictedCostClass, PriorApprovalItem, AwardRuleSetVersion, Award, MainModel]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class GrantRules:
    """Award-specific limit register for sponsored-programs compliance analysts."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _today(self, award_id: Optional[str] = None) -> date:
        time_zone = self.config.time_zone
        if award_id is not None:
            award = self.config.awards.get(award_id)
            if award is not None:
                time_zone = award.time_zone
        return _local_date(self.config.current_time, time_zone)

    def _versions_for(self, award_id: str) -> List[AwardRuleSetVersion]:
        versions = [
            version
            for version in self.config.rule_sets.values()
            if version.award_id == award_id
        ]
        return sorted(versions, key=lambda v: (v.effective_from, v.rule_set_id))

    def _governing_version(
        self, award_id: str, expense_date: date
    ) -> Optional[AwardRuleSetVersion]:
        matching = [
            version
            for version in self._versions_for(award_id)
            if date.fromisoformat(version.effective_from) <= expense_date
            and (
                version.effective_to is None
                or expense_date <= date.fromisoformat(version.effective_to)
            )
        ]
        if not matching:
            return None
        return max(matching, key=lambda v: (v.effective_from, v.rule_set_id))

    # -- public tools -------------------------------------------------------

    @tool
    def list_rule_sets(self, award_id: str) -> dict:
        """List every published rule set version for one award, newest first.

        Read-only; it changes no register record. Precondition: the award is registered
        here. Status is computed from current_time at read time, so the version governing
        a past expense date can be seen alongside the version in force today.

        Args:
            award_id: Registered award identifier, e.g. "AF-2026-0417" as named in the
                claim correspondence and used by the invoice queue.

        Returns:
            Object with award_id, count and rule_sets ordered by effective_from descending;
            each carries rule_set_id, version_label, effective window, computed status,
            authority, supersedes_rule_set_id and published_at. Refusals carry an error object.
        """
        if not isinstance(award_id, str):
            return _error(
                "INVALID_INPUT",
                "award_id must be a string award identifier such as AF-2026-0417.",
                "award_id",
            )
        if not award_id.strip():
            return _error(
                "INVALID_INPUT",
                "award_id must not be blank; pass the award identifier such as AF-2026-0417.",
                "award_id",
            )
        if award_id not in self.config.awards:
            return _error(
                "NOT_FOUND",
                f"No rule register exists for award {award_id}.",
                "award_id",
            )
        today = self._today(award_id)
        versions = sorted(
            self._versions_for(award_id),
            key=lambda version: (version.effective_from, version.rule_set_id),
            reverse=True,
        )
        return {
            "award_id": award_id,
            "count": len(versions),
            "rule_sets": [_version_summary(version, today) for version in versions],
        }

    @tool
    def resolve_category_rule(
        self,
        award_id: str,
        category: str,
        expense_date: str,
        unit_quantity: Optional[int] = None,
    ) -> dict:
        """Resolve the award limit for one exact category on one expense date.

        Read-only; it touches no invoice state, balance, posting or worksheet cell. The
        version is selected by the America/New_York expense date (never by current_time,
        which only labels status), and the choice is echoed so the caller can see which
        version answered.

        Args:
            award_id: Registered award identifier, e.g. "AF-2026-0417".
            category: Exact claim category: "Travel", "Lab Supplies" or
                "Conference Registration". Matched exactly; no fuzzy or case-insensitive
                match, and restricted cost classes are not categories.
            expense_date: Service/transaction date of the line as YYYY-MM-DD, e.g.
                "2026-06-18"; not the reconciliation date.
            unit_quantity: Optional count of cap units (attendees, trips, days, items)
                counted by the caller from claim evidence; at least 1. When supplied the
                response adds cap_total_amount in USD.

        Returns:
            Object with award_id, expense_date, rule_set (identity, window, status,
            authority), category_rule (cap, unit basis, receipt threshold, flags,
            over_cap_treatment, citations), unit_quantity, cap_total_amount (null without a
            count or cap), restricted_cost_classes and prior_approval_items.
        """
        if not isinstance(award_id, str):
            return _error(
                "INVALID_INPUT",
                "award_id must be a string award identifier such as AF-2026-0417.",
                "award_id",
            )
        if not award_id.strip():
            return _error(
                "INVALID_INPUT",
                "award_id must not be blank; pass the award identifier such as AF-2026-0417.",
                "award_id",
            )
        if not isinstance(category, str):
            return _error(
                "INVALID_INPUT",
                "category must be one of: Travel, Lab Supplies, Conference Registration.",
                "category",
            )
        if expense_date is None or _parse_iso_date(expense_date) is None:
            return _error(
                "INVALID_INPUT",
                "expense_date must be a calendar date in YYYY-MM-DD form, e.g. 2026-06-18.",
                "expense_date",
            )
        if unit_quantity is not None:
            if isinstance(unit_quantity, bool) or not isinstance(unit_quantity, int):
                return _error(
                    "INVALID_INPUT",
                    "unit_quantity must be a whole number of cap units, at least 1.",
                    "unit_quantity",
                )
            if unit_quantity < 1:
                return _error(
                    "INVALID_INPUT",
                    "unit_quantity must be at least 1; omit it when no count is needed.",
                    "unit_quantity",
                )
        if award_id not in self.config.awards:
            return _error(
                "NOT_FOUND",
                f"No rule register exists for award {award_id}.",
                "award_id",
            )
        if category not in CATEGORY_CATALOG:
            return _error(
                "NOT_FOUND",
                f"Category {category!r} is not in the award category catalog. "
                f"Allowed values: {', '.join(CATEGORY_CATALOG)}.",
                "category",
            )
        expense_day = _parse_iso_date(expense_date)
        version = self._governing_version(award_id, expense_day)
        if version is None:
            versions = self._versions_for(award_id)
            last_window = (
                f"the latest published version {versions[-1].rule_set_id} ends "
                f"{versions[-1].effective_to or 'open-ended'}"
                if versions
                else "the award has no published version"
            )
            return _error(
                "NO_EFFECTIVE_RULE",
                f"No published rule set for award {award_id} covers expense date "
                f"{expense_date}; {last_window}. No neighbouring version was substituted.",
                "expense_date",
            )
        category_rule = next(
            (rule for rule in version.category_rules if rule.category == category), None
        )
        if category_rule is None:
            return _error(
                "NOT_FOUND",
                f"Rule set {version.rule_set_id} carries no rule for category "
                f"{category!r}; allowed values: {', '.join(CATEGORY_CATALOG)}.",
                "category",
            )
        today = self._today(award_id)
        return {
            "award_id": award_id,
            "expense_date": expense_date,
            "rule_set": _version_summary(version, today),
            "category_rule": category_rule.model_dump(),
            "unit_quantity": unit_quantity,
            "cap_total_amount": (
                _cap_total(category_rule.cap_amount, unit_quantity)
                if unit_quantity is not None
                else None
            ),
            "restricted_cost_classes": [
                entry.model_dump() for entry in version.restricted_cost_classes
            ],
            "prior_approval_items": [
                entry.model_dump() for entry in version.prior_approval_items
            ],
        }

    @tool
    def get_rule_set(self, rule_set_id: str) -> dict:
        """Read one published rule set version in full by its identifier.

        Read-only; it cannot create, edit, supersede or back-date a version. Superseded and
        scheduled versions stay readable so a quoted term can be refuted by readback rather
        than by editing the register.

        Args:
            rule_set_id: Published version identifier such as "RS-2026-01", obtained from
                list_rule_sets or from the rule_set object returned by
                resolve_category_rule.

        Returns:
            The complete immutable version: identity, award, label, effective window,
            computed status, authority, predecessor, published_at, all category_rules,
            restricted_cost_classes and prior_approval_items. Refusals carry an error object.
        """
        if not isinstance(rule_set_id, str):
            return _error(
                "INVALID_INPUT",
                "rule_set_id must be a string such as RS-2026-01.",
                "rule_set_id",
            )
        if not rule_set_id.strip():
            return _error(
                "NOT_FOUND",
                "No rule set was identified; pass a rule_set_id such as RS-2026-01.",
                "rule_set_id",
            )
        version = self.config.rule_sets.get(rule_set_id)
        if version is None:
            return _error(
                "NOT_FOUND",
                f"No rule set {rule_set_id} exists in the register.",
                "rule_set_id",
            )
        return _version_payload(version, self._today(version.award_id))

    @tool
    def resolve_period_coverage(self, award_id: str, date_from: str, date_to: str) -> dict:
        """Show which rule set version or versions govern a span of expense dates.

        Read-only; it writes nothing. Use it to confirm a claim window sits under one
        version, or to detect a claim spanning a rule change.

        Args:
            award_id: Registered award identifier, e.g. "AF-2026-0417".
            date_from: First date of the span in YYYY-MM-DD form, inclusive.
            date_to: Last date of the span in YYYY-MM-DD form, inclusive; not earlier
                than date_from.

        Returns:
            Object with award_id, date_from, date_to, covered_by_single_version and
            rule_sets (distinct versions overlapping the span, ascending effective_from),
            each with identity, window, status and authority. Refusals carry an error object.
        """
        if not isinstance(award_id, str):
            return _error(
                "INVALID_INPUT",
                "award_id must be a string award identifier such as AF-2026-0417.",
                "award_id",
            )
        if not award_id.strip():
            return _error(
                "INVALID_INPUT",
                "award_id must not be blank; pass the award identifier such as AF-2026-0417.",
                "award_id",
            )
        start = _parse_iso_date(date_from)
        if start is None:
            return _error(
                "INVALID_INPUT",
                "date_from must be a calendar date in YYYY-MM-DD form, e.g. 2026-06-01.",
                "date_from",
            )
        end = _parse_iso_date(date_to)
        if end is None:
            return _error(
                "INVALID_INPUT",
                "date_to must be a calendar date in YYYY-MM-DD form, e.g. 2026-06-30.",
                "date_to",
            )
        if start > end:
            return _error(
                "INVALID_INPUT",
                f"date_from {date_from} must not be later than date_to {date_to}.",
                "date_from",
            )
        if award_id not in self.config.awards:
            return _error(
                "NOT_FOUND",
                f"No rule register exists for award {award_id}.",
                "award_id",
            )
        versions = self._versions_for(award_id)
        covered: List[AwardRuleSetVersion] = []
        cursor = start
        while cursor <= end:
            governing = None
            for candidate in versions:
                candidate_start = date.fromisoformat(candidate.effective_from)
                candidate_end = (
                    date.fromisoformat(candidate.effective_to)
                    if candidate.effective_to
                    else None
                )
                if candidate_start <= cursor and (
                    candidate_end is None or cursor <= candidate_end
                ):
                    if governing is None or candidate.effective_from >= governing.effective_from:
                        governing = candidate
            if governing is None:
                last_window = (
                    f"the latest published version {versions[-1].rule_set_id} ends "
                    f"{versions[-1].effective_to or 'open-ended'}"
                    if versions
                    else "the award has no published version"
                )
                return _error(
                    "UNCOVERED_PERIOD",
                    f"No published rule set covers {cursor.isoformat()} for award "
                    f"{award_id}; {last_window}.",
                    "date_from" if cursor == start else "date_to",
                )
            if all(entry.rule_set_id != governing.rule_set_id for entry in covered):
                covered.append(governing)
            if governing.effective_to is None:
                break
            cursor = date.fromisoformat(governing.effective_to) + timedelta(days=1)
        today = self._today(award_id)
        return {
            "award_id": award_id,
            "date_from": date_from,
            "date_to": date_to,
            "covered_by_single_version": len(covered) == 1,
            "rule_sets": [_version_summary(version, today) for version in covered],
        }


TOOL_CLASS = GrantRules
