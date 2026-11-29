from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:
    from zoneinfo import ZoneInfo

    _NEW_YORK = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - only when the host has no tz database
    _NEW_YORK = timezone(timedelta(hours=-4))


MENU_REFERENCE = "bellwether-friday-family-style"
MERCHANT_NAME = "Bellwether Kitchen"
MERCHANT_ADDRESS = "743 Haywood Road, West Asheville, Asheville, North Carolina, USA"
TIME_ZONE = "America/New_York"

ALLERGEN_CODES = ("gluten", "dairy", "tree_nut")
DIET_TAGS = ("vegetarian", "gluten_free")
VERSION_STATUSES = ("draft", "published", "superseded", "withdrawn")
WITHDRAWAL_REASON_CODES = (
    "incorrect_price",
    "incorrect_allergen_declaration",
    "dish_discontinued",
    "service_cancelled",
)
SERVICE_STYLES = ("family_style",)
DAY_NAMES = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
EVENT_TYPES = (
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "version_published",
    "version_superseded",
    "version_withdrawn",
)
_UNSET = "__unset__"

AUTHORING_POLICY = {
    "seed": ["/menus", "/versions", "/dish_lines", "/recipes"],
    "advance": [],
    "protected": [
        "/current_time",
        "/menus/*/menu_reference",
        "/menus/*/merchant_name",
        "/menus/*/merchant_address",
        "/versions/*/version_key",
        "/versions/*/menu_reference",
        "/versions/*/version_number",
        "/dish_lines/*/line_key",
        "/recipes/*/recipe_reference",
        "/events",
    ],
    "collections": {
        "/menus": {"key": "menu_reference"},
        "/versions": {"key": "version_key"},
        "/dish_lines": {"key": "line_key"},
        "/recipes": {"key": "recipe_reference"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}


class Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra: object) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def payload(self) -> dict:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        error.update(self.extra)
        return {"error": error}


class Availability(BaseModel):
    day_of_week: Literal[
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"
    ]
    start_local_time: str
    end_local_time: str
    time_zone: Literal["America/New_York"] = "America/New_York"


class PriceMoney(BaseModel):
    amount: int
    currency: Literal["USD"] = "USD"


class RecipeStep(BaseModel):
    position: int = Field(ge=1)
    text: str


class Menu(BaseModel):
    menu_reference: str
    merchant_name: str = MERCHANT_NAME
    merchant_address: str = MERCHANT_ADDRESS
    title: str = "Friday Family-Style Supper"
    service_style: Literal["family_style"] = "family_style"
    time_zone: Literal["America/New_York"] = "America/New_York"
    current_published_version_number: Optional[int] = None
    open_draft_version_number: Optional[int] = None


class MenuVersion(BaseModel):
    version_key: str
    menu_reference: str
    version_number: int = Field(ge=1)
    status: Literal["draft", "published", "superseded", "withdrawn"]
    title: Optional[str] = None
    service_date: Optional[str] = None
    availability: Optional[Availability] = None
    price_minor_units: Optional[int] = Field(default=None, ge=0)
    change_note: str
    source: str
    published_at: Optional[str] = None
    published_by: Optional[str] = None
    supersedes_version_number: Optional[int] = None
    superseded_by_version_number: Optional[int] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason_code: Optional[
        Literal[
            "incorrect_price",
            "incorrect_allergen_declaration",
            "dish_discontinued",
            "service_cancelled",
        ]
    ] = None
    next_line_number: int = 1


class DishLine(BaseModel):
    line_key: str
    menu_reference: str
    version_number: int
    line_reference: str
    position: int = Field(ge=1)
    section: str
    dish_name: str
    description: str = ""
    allergen_codes: Optional[
        List[Literal["gluten", "dairy", "tree_nut"]]
    ] = None
    diet_tags: List[Literal["vegetarian", "gluten_free"]] = Field(default_factory=list)
    variant_of_line_reference: Optional[str] = None


class Recipe(BaseModel):
    recipe_reference: str
    menu_reference: str
    version_number: int
    line_reference: str
    dish_name: str
    yield_text: Optional[str] = None
    ingredients: List[str]
    steps: List[RecipeStep]


class MenuVersionEvent(BaseModel):
    event_id: str
    menu_reference: str
    event_type: Literal[
        "draft_created",
        "draft_updated",
        "draft_discarded",
        "version_published",
        "version_superseded",
        "version_withdrawn",
    ]
    version_number: int
    occurred_at: str
    actor: str = "menu_editor"
    detail: Optional[str] = None


def _version_key(version_number: int) -> str:
    return f"{MENU_REFERENCE}::{version_number}"


def _seed_menus() -> Dict[str, Menu]:
    return {
        MENU_REFERENCE: Menu(
            menu_reference=MENU_REFERENCE,
            current_published_version_number=1,
            open_draft_version_number=None,
        )
    }


def _seed_versions() -> Dict[str, MenuVersion]:
    key = _version_key(1)
    return {
        key: MenuVersion(
            version_key=key,
            menu_reference=MENU_REFERENCE,
            version_number=1,
            status="published",
            title="Friday Family-Style Supper",
            service_date="2026-07-24",
            availability=Availability(
                day_of_week="friday",
                start_local_time="18:45",
                end_local_time="21:30",
            ),
            price_minor_units=3800,
            change_note="Friday 24 July family-style supper, first publication",
            source="new",
            published_at="2026-07-17T15:30:00-04:00",
            published_by="menu_editor",
            supersedes_version_number=None,
            superseded_by_version_number=None,
            next_line_number=8,
        )
    }


def _seed_dish_lines() -> Dict[str, DishLine]:
    rows = [
        (
            "L1",
            1,
            "To Begin",
            "Tomato and Cucumber Salad",
            "Heirloom tomatoes, cucumber and basil with a lemon dressing",
            [],
            ["vegetarian", "gluten_free"],
            None,
        ),
        (
            "L2",
            2,
            "To Begin",
            "Buttermilk Biscuits",
            "Warm biscuits with cultured butter",
            ["gluten", "dairy"],
            [],
            None,
        ),
        (
            "L3",
            3,
            "Mains",
            "Summer Vegetable Cassoulet",
            "Flageolet beans, courgette, tomato and thyme under a dairy crumb",
            ["dairy"],
            ["vegetarian"],
            None,
        ),
        (
            "L4",
            4,
            "Mains",
            "Summer Vegetable Cassoulet, Gluten-Free",
            "Flageolet beans, courgette and tomato under a gluten-free crumb",
            ["dairy"],
            ["vegetarian", "gluten_free"],
            "L3",
        ),
        (
            "L5",
            5,
            "Mains",
            "Skillet Chicken with Herb Dumplings",
            "Buttermilk-braised chicken with parsley dumplings",
            ["gluten", "dairy"],
            [],
            None,
        ),
        (
            "L6",
            6,
            "Sides",
            "Griddled Cornbread",
            "Buttermilk cornbread from the griddle",
            ["gluten", "dairy"],
            [],
            None,
        ),
        (
            "L7",
            7,
            "To Finish",
            "Peach and Blackberry Crumble",
            "Summer fruit under an oat and almond crumble",
            ["gluten", "dairy", "tree_nut"],
            [],
            None,
        ),
    ]
    result: Dict[str, DishLine] = {}
    for ref, pos, section, name, desc, allergens, diets, variant in rows:
        key = f"{_version_key(1)}::{ref}"
        result[key] = DishLine(
            line_key=key,
            menu_reference=MENU_REFERENCE,
            version_number=1,
            line_reference=ref,
            position=pos,
            section=section,
            dish_name=name,
            description=desc,
            allergen_codes=list(allergens),
            diet_tags=list(diets),
            variant_of_line_reference=variant,
        )
    return result


def _seed_recipes() -> Dict[str, Recipe]:
    rows = {
        "L3": Recipe(
            recipe_reference="recipe-v1-L3",
            menu_reference=MENU_REFERENCE,
            version_number=1,
            line_reference="L3",
            dish_name="Summer Vegetable Cassoulet",
            yield_text="12 servings",
            ingredients=[
                "1.5 kg dried flageolet beans, soaked overnight",
                "3 courgettes, cut into half-moons",
                "800 g tomatoes, roughly chopped",
                "1 tbsp fresh thyme leaves",
                "120 g coarse breadcrumbs",
                "80 g unsalted butter, melted",
            ],
            steps=[
                RecipeStep(
                    position=1,
                    text="Simmer the soaked beans in unsalted water until tender, about 40 minutes.",
                ),
                RecipeStep(
                    position=2,
                    text="Sweat the courgette and tomato with thyme, then fold in the beans.",
                ),
                RecipeStep(
                    position=3,
                    text="Toss the breadcrumbs with melted butter, scatter over the beans and bake until golden.",
                ),
            ],
        ),
        "L4": Recipe(
            recipe_reference="recipe-v1-L4",
            menu_reference=MENU_REFERENCE,
            version_number=1,
            line_reference="L4",
            dish_name="Summer Vegetable Cassoulet, Gluten-Free",
            yield_text="12 servings",
            ingredients=[
                "1.5 kg dried flageolet beans, soaked overnight",
                "3 courgettes, cut into half-moons",
                "800 g tomatoes, roughly chopped",
                "1 tbsp fresh thyme leaves",
                "120 g gluten-free breadcrumbs",
                "80 g unsalted butter, melted",
            ],
            steps=[
                RecipeStep(
                    position=1,
                    text="Simmer the soaked beans in unsalted water until tender, about 40 minutes.",
                ),
                RecipeStep(
                    position=2,
                    text="Sweat the courgette and tomato with thyme, then fold in the beans.",
                ),
                RecipeStep(
                    position=3,
                    text="Toss the gluten-free breadcrumbs with melted butter, scatter over the beans and bake until golden.",
                ),
            ],
        ),
    }
    return {recipe.recipe_reference: recipe for recipe in rows.values()}


def _seed_events() -> Dict[str, MenuVersionEvent]:
    event = MenuVersionEvent(
        event_id="evt-1",
        menu_reference=MENU_REFERENCE,
        event_type="version_published",
        version_number=1,
        occurred_at="2026-07-17T15:30:00-04:00",
        actor="menu_editor",
        detail="Friday 24 July family-style supper, first publication",
    )
    return {event.event_id: event}


class MenuBoardState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    menus: Dict[str, Menu] = Field(default_factory=_seed_menus)
    versions: Dict[str, MenuVersion] = Field(default_factory=_seed_versions)
    dish_lines: Dict[str, DishLine] = Field(default_factory=_seed_dish_lines)
    recipes: Dict[str, Recipe] = Field(default_factory=_seed_recipes)
    events: Dict[str, MenuVersionEvent] = Field(default_factory=_seed_events)
    event_seq: int = 0


DATABASE_SCHEMA = [
    Availability,
    PriceMoney,
    RecipeStep,
    Menu,
    MenuVersion,
    DishLine,
    Recipe,
    MenuVersionEvent,
    MenuBoardState,
]


def _err(code: str, message: str, field: Optional[str] = None, **extra: object) -> dict:
    return Refusal(code, message, field, **extra).payload()


def _require_str(value: object, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise Refusal("invalid_request", f"{field} must be a string.", field)
    if not allow_empty and value.strip() == "":
        raise Refusal("invalid_request", f"{field} must not be blank.", field)
    return value


def _require_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("invalid_request", f"{field} must be an integer.", field)
    return value


def _parse_date_strict(value: object) -> str:
    if not isinstance(value, str):
        raise Refusal("invalid_service_date", "service_date must be a YYYY-MM-DD string.", "service_date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise Refusal(
            "invalid_service_date",
            "service_date must be a real calendar date in YYYY-MM-DD form.",
            "service_date",
        ) from exc
    if parsed.isoformat() != value:
        raise Refusal(
            "invalid_service_date",
            "service_date must be zero-padded YYYY-MM-DD, for example 2026-07-24.",
            "service_date",
        )
    return value


_TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")


def _validate_availability(value: object) -> Availability:
    if not isinstance(value, dict):
        raise Refusal("invalid_availability", "availability must be an object.", "availability")
    day = value.get("day_of_week")
    start = value.get("start_local_time")
    end = value.get("end_local_time")
    if not isinstance(day, str) or day not in DAY_NAMES:
        raise Refusal(
            "invalid_availability",
            "day_of_week must be one of " + ", ".join(DAY_NAMES) + ".",
            "availability",
        )
    if not isinstance(start, str) or not _TIME_RE.match(start):
        raise Refusal(
            "invalid_availability",
            "start_local_time must be HH:MM in 24-hour local time.",
            "availability",
        )
    if not isinstance(end, str) or not _TIME_RE.match(end):
        raise Refusal(
            "invalid_availability",
            "end_local_time must be HH:MM in 24-hour local time.",
            "availability",
        )
    if end <= start:
        raise Refusal(
            "invalid_availability",
            "end_local_time must be later than start_local_time.",
            "availability",
        )
    return Availability(
        day_of_week=day,
        start_local_time=start,
        end_local_time=end,
        time_zone=TIME_ZONE,
    )


def _validate_price(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal(
            "invalid_price",
            "price_per_head_usd must be a positive number with at most two decimals.",
            "price_per_head_usd",
        )
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise Refusal(
            "invalid_price",
            "price_per_head_usd must be a positive number with at most two decimals.",
            "price_per_head_usd",
        ) from exc
    if not amount.is_finite() or amount <= 0:
        raise Refusal(
            "invalid_price",
            "price_per_head_usd must be a finite positive amount.",
            "price_per_head_usd",
        )
    scaled = amount * 100
    if scaled != scaled.to_integral_value():
        raise Refusal(
            "invalid_price",
            "price_per_head_usd may have at most two decimal places.",
            "price_per_head_usd",
        )
    return int(scaled)


def _validate_allergen_codes(value: object) -> List[str]:
    if not isinstance(value, list):
        raise Refusal(
            "allergen_codes_not_declared",
            "allergen_codes must be an explicit array, possibly empty.",
            "allergen_codes",
        )
    for code in value:
        if not isinstance(code, str) or code not in ALLERGEN_CODES:
            raise Refusal(
                "invalid_allergen_code",
                "allergen_codes may contain only gluten, dairy or tree_nut.",
                "allergen_codes",
            )
    return list(value)


def _validate_diet_tags(value: object) -> List[str]:
    if not isinstance(value, list):
        raise Refusal("invalid_diet_tag", "diet_tags must be an array.", "diet_tags")
    for tag in value:
        if not isinstance(tag, str) or tag not in DIET_TAGS:
            raise Refusal(
                "invalid_diet_tag",
                "diet_tags may contain only vegetarian or gluten_free.",
                "diet_tags",
            )
    return list(value)


def _local_now(cfg: MenuBoardState) -> str:
    instant = datetime.fromisoformat(cfg.current_time)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(_NEW_YORK).isoformat(timespec="seconds")


def _price_pair(minor: Optional[int]) -> tuple:
    if minor is None:
        return None, None
    return minor / 100, {"amount": minor, "currency": "USD"}


def _availability_dict(availability: Optional[Availability]) -> Optional[dict]:
    if availability is None:
        return None
    return {
        "day_of_week": availability.day_of_week,
        "start_local_time": availability.start_local_time,
        "end_local_time": availability.end_local_time,
        "time_zone": availability.time_zone,
    }


def _find_menu(cfg: MenuBoardState, menu_reference: object) -> Menu:
    reference = _require_str(menu_reference, "menu_reference")
    menu = cfg.menus.get(reference)
    if menu is None:
        raise Refusal("menu_not_found", f"No menu exists with reference {reference}.", "menu_reference")
    return menu


def _find_version(cfg: MenuBoardState, menu_reference: str, version_number: int) -> Optional[MenuVersion]:
    for version in cfg.versions.values():
        if version.menu_reference == menu_reference and version.version_number == version_number:
            return version
    return None


def _versions_for(cfg: MenuBoardState, menu_reference: str) -> List[MenuVersion]:
    return sorted(
        [v for v in cfg.versions.values() if v.menu_reference == menu_reference],
        key=lambda v: v.version_number,
    )


def _lines_for(cfg: MenuBoardState, menu_reference: str, version_number: int) -> List[DishLine]:
    return sorted(
        [
            line
            for line in cfg.dish_lines.values()
            if line.menu_reference == menu_reference and line.version_number == version_number
        ],
        key=lambda line: (line.position, line.line_reference),
    )


def _line_for(
    cfg: MenuBoardState, menu_reference: str, version_number: int, line_reference: str
) -> Optional[DishLine]:
    for line in cfg.dish_lines.values():
        if (
            line.menu_reference == menu_reference
            and line.version_number == version_number
            and line.line_reference == line_reference
        ):
            return line
    return None


def _recipe_for(
    cfg: MenuBoardState, menu_reference: str, version_number: int, line_reference: str
) -> Optional[Recipe]:
    for recipe in cfg.recipes.values():
        if (
            recipe.menu_reference == menu_reference
            and recipe.version_number == version_number
            and recipe.line_reference == line_reference
        ):
            return recipe
    return None


def _is_current(cfg: MenuBoardState, version: MenuVersion) -> bool:
    menu = cfg.menus.get(version.menu_reference)
    return bool(
        menu is not None
        and menu.current_published_version_number == version.version_number
        and version.status == "published"
    )


def _next_version_number(cfg: MenuBoardState, menu_reference: str) -> int:
    numbers = [v.version_number for v in cfg.versions.values() if v.menu_reference == menu_reference]
    return max(numbers, default=0) + 1


def _next_line_number(version: MenuVersion, lines: List[DishLine]) -> int:
    highest = version.next_line_number - 1
    for line in lines:
        match = re.fullmatch(r"L([0-9]+)", line.line_reference)
        if match:
            highest = max(highest, int(match.group(1)))
    return highest + 1


def _append_event(
    cfg: MenuBoardState,
    event_type: str,
    version_number: int,
    detail: Optional[str],
) -> MenuVersionEvent:
    number = cfg.event_seq
    while True:
        number += 1
        event_id = f"evt-{number}"
        if event_id not in cfg.events:
            break
    cfg.event_seq = number
    event = MenuVersionEvent(
        event_id=event_id,
        menu_reference=MENU_REFERENCE,
        event_type=event_type,
        version_number=version_number,
        occurred_at=_local_now(cfg),
        actor="menu_editor",
        detail=detail,
    )
    cfg.events[event_id] = event
    return event


def _line_public(cfg: MenuBoardState, line: DishLine) -> dict:
    recipe = _recipe_for(cfg, line.menu_reference, line.version_number, line.line_reference)
    return {
        "line_reference": line.line_reference,
        "position": line.position,
        "section": line.section,
        "dish_name": line.dish_name,
        "description": line.description,
        "allergen_codes": list(line.allergen_codes) if line.allergen_codes is not None else None,
        "diet_tags": list(line.diet_tags),
        "variant_of_line_reference": line.variant_of_line_reference,
        "has_recipe": recipe is not None,
    }


def _recipe_public(recipe: Recipe, version: MenuVersion, line: Optional[DishLine]) -> dict:
    return {
        "recipe_reference": recipe.recipe_reference,
        "menu_reference": recipe.menu_reference,
        "version_number": recipe.version_number,
        "line_reference": recipe.line_reference,
        "dish_name": recipe.dish_name,
        "diet_tags": list(line.diet_tags) if line is not None else [],
        "yield": recipe.yield_text,
        "ingredients": list(recipe.ingredients),
        "steps": [
            {"position": step.position, "text": step.text} for step in recipe.steps
        ],
        "version_status": version.status,
    }


def _event_order_key(event: MenuVersionEvent) -> tuple:
    """Order events by occurrence instant, then by their numeric append sequence."""
    try:
        sequence = int(event.event_id.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        sequence = 0
    return (datetime.fromisoformat(event.occurred_at), sequence)


def _readiness(cfg: MenuBoardState, version: MenuVersion) -> dict:
    missing: List[str] = []
    lines = _lines_for(cfg, version.menu_reference, version.version_number)
    if not lines:
        missing.append("dish_lines_present")
    if version.title is None or version.title.strip() == "":
        missing.append("title_present")
    if version.price_minor_units is None or version.price_minor_units <= 0:
        missing.append("price_positive")
    if version.service_date is None:
        missing.append("service_date_present")
    else:
        try:
            _parse_date_strict(version.service_date)
        except Refusal:
            missing.append("service_date_present")
    if version.availability is None:
        missing.append("availability_complete")
    else:
        try:
            _validate_availability(
                {
                    "day_of_week": version.availability.day_of_week,
                    "start_local_time": version.availability.start_local_time,
                    "end_local_time": version.availability.end_local_time,
                }
            )
        except Refusal:
            missing.append("availability_complete")
    for line in lines:
        if line.allergen_codes is None:
            missing.append(f"line_{line.line_reference}_allergen_codes_not_declared")
    return {"ready": len(missing) == 0, "missing": missing}


def _version_public(
    cfg: MenuBoardState,
    version: MenuVersion,
    include_withdrawal: bool = True,
    include_source: bool = False,
) -> dict:
    price, money = _price_pair(version.price_minor_units)
    payload: Dict[str, object] = {
        "menu_reference": version.menu_reference,
        "version_number": version.version_number,
        "status": version.status,
        "is_current": _is_current(cfg, version),
        "title": version.title,
        "service_date": version.service_date,
        "availability": _availability_dict(version.availability),
        "price_per_head_usd": price,
        "price_money": money,
        "change_note": version.change_note,
        "published_at": version.published_at,
        "published_by": version.published_by,
        "supersedes_version_number": version.supersedes_version_number,
        "superseded_by_version_number": version.superseded_by_version_number,
    }
    if include_source:
        payload["source"] = version.source
    if include_withdrawal:
        payload["withdrawn_at"] = version.withdrawn_at
        payload["withdrawal_reason_code"] = version.withdrawal_reason_code
    payload["dish_lines"] = [_line_public(cfg, line) for line in _lines_for(cfg, version.menu_reference, version.version_number)]
    return payload


def _draft_public(cfg: MenuBoardState, version: MenuVersion) -> dict:
    price, money = _price_pair(version.price_minor_units)
    return {
        "menu_reference": version.menu_reference,
        "version_number": version.version_number,
        "status": version.status,
        "title": version.title,
        "service_date": version.service_date,
        "availability": _availability_dict(version.availability),
        "price_per_head_usd": price,
        "price_money": money,
        "change_note": version.change_note,
        "source": version.source,
        "dish_lines": [_line_public(cfg, line) for line in _lines_for(cfg, version.menu_reference, version.version_number)],
        "publish_readiness": _readiness(cfg, version),
    }


def _version_summary(cfg: MenuBoardState, version: MenuVersion) -> dict:
    price, _ = _price_pair(version.price_minor_units)
    return {
        "version_number": version.version_number,
        "status": version.status,
        "is_current": _is_current(cfg, version),
        "service_date": version.service_date,
        "price_per_head_usd": price,
        "change_note": version.change_note,
        "published_at": version.published_at,
        "superseded_by_version_number": version.superseded_by_version_number,
        "withdrawn_at": version.withdrawn_at,
        "withdrawal_reason_code": version.withdrawal_reason_code,
    }


def _draft_or_refuse(cfg: MenuBoardState, menu_reference: str) -> MenuVersion:
    menu = _find_menu(cfg, menu_reference)
    if menu.open_draft_version_number is None:
        raise Refusal("no_open_draft", "This menu has no open draft version.", "menu_reference")
    version = _find_version(cfg, menu_reference, menu.open_draft_version_number)
    if version is None or version.status != "draft":
        raise Refusal("no_open_draft", "This menu has no open draft version.", "menu_reference")
    return version


def _check_variant_target(
    cfg: MenuBoardState,
    version: MenuVersion,
    line_reference: str,
    target_reference: Optional[str],
) -> None:
    if target_reference is None:
        return
    if target_reference == line_reference:
        raise Refusal(
            "invalid_variant_reference",
            "A dish line cannot be a variant of itself.",
            "variant_of_line_reference",
        )
    target = _line_for(cfg, version.menu_reference, version.version_number, target_reference)
    if target is None:
        raise Refusal(
            "invalid_variant_reference",
            "variant_of_line_reference must name an existing line of the same draft.",
            "variant_of_line_reference",
        )
    if target.variant_of_line_reference is not None:
        raise Refusal(
            "invalid_variant_reference",
            "The variant target must be an ordinary line, not itself a variant.",
            "variant_of_line_reference",
        )
    for other in _lines_for(cfg, version.menu_reference, version.version_number):
        if other.line_reference != line_reference and other.variant_of_line_reference == line_reference:
            raise Refusal(
                "invalid_variant_reference",
                "A line that other variants point at cannot itself become a variant.",
                "variant_of_line_reference",
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    try:
        state = MenuBoardState(**after)
    except Exception as exc:
        raise ValueError(f"State does not validate: {exc}") from exc

    seen_versions: Dict[tuple, str] = {}
    for key, version in state.versions.items():
        if version.menu_reference not in state.menus:
            raise ValueError(
                f"Version {key} names unknown menu {version.menu_reference}; "
                "accepted menus are " + ", ".join(sorted(state.menus)) + "."
            )
        pair = (version.menu_reference, version.version_number)
        if pair in seen_versions:
            raise ValueError(
                f"Version {key} duplicates version_number {version.version_number} for "
                f"menu {version.menu_reference}; each menu version number must be unique."
            )
        seen_versions[pair] = key

    seen_lines: Dict[tuple, str] = {}
    for key, line in state.dish_lines.items():
        version = state.versions.get(_version_key(line.version_number))
        if version is None or version.menu_reference != line.menu_reference:
            raise ValueError(
                f"Dish line {key} names version {line.version_number} of menu "
                f"{line.menu_reference}, which does not exist."
            )
        line_pair = (line.menu_reference, line.version_number, line.line_reference)
        if line_pair in seen_lines:
            raise ValueError(
                f"Dish line {key} reuses line_reference {line.line_reference} in version "
                f"{line.version_number}; line references must be unique within a version."
            )
        seen_lines[line_pair] = key

    for key, recipe in state.recipes.items():
        line = _line_for(state, recipe.menu_reference, recipe.version_number, recipe.line_reference)
        if line is None:
            raise ValueError(
                f"Recipe {key} binds to line {recipe.line_reference} of version "
                f"{recipe.version_number}, which does not exist."
            )

    for key, menu in state.menus.items():
        if menu.current_published_version_number is not None:
            current = _find_version(state, key, menu.current_published_version_number)
            if current is None or current.status != "published":
                raise ValueError(
                    f"Menu {key} current_published_version_number is "
                    f"{menu.current_published_version_number}; it must name a published version."
                )
        if menu.open_draft_version_number is not None:
            draft = _find_version(state, key, menu.open_draft_version_number)
            if draft is None or draft.status != "draft":
                raise ValueError(
                    f"Menu {key} open_draft_version_number is "
                    f"{menu.open_draft_version_number}; it must name a draft version."
                )
        published = [v for v in state.versions.values() if v.menu_reference == key and v.status == "published"]
        if len(published) > 1:
            raise ValueError(
                f"Menu {key} has more than one published version; at most one version may be current."
            )
        if published and menu.current_published_version_number != published[0].version_number:
            raise ValueError(
                f"Menu {key} current_published_version_number must be "
                f"{published[0].version_number}, the single published version."
            )
        if not published and menu.current_published_version_number is not None:
            raise ValueError(
                f"Menu {key} has no published version but current_published_version_number is set."
            )


class MenuBoard:
    def __init__(self, config: dict):
        self.config = MenuBoardState(**config)

    # ------------------------------------------------------------------ reads

    @tool
    def get_current_menu(self, menu_reference: str) -> dict:
        """Return the currently published menu version for Bellwether Kitchen.

        Args:
            menu_reference: Menu identifier, normally bellwether-friday-family-style.

        Returns:
            The current published version with its pinned reference, USD per-head price,
            service availability and every dish line's allergen and diet codes, or an error.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            if menu.current_published_version_number is None:
                raise Refusal(
                    "no_published_version",
                    "This menu has no current published version.",
                    "menu_reference",
                )
            version = _find_version(
                self.config, menu.menu_reference, menu.current_published_version_number
            )
            if version is None or version.status != "published":
                raise Refusal(
                    "no_published_version",
                    "This menu has no current published version.",
                    "menu_reference",
                )
            payload = _version_public(self.config, version, include_withdrawal=False)
            return {
                "menu_reference": menu.menu_reference,
                "merchant_name": menu.merchant_name,
                "merchant_address": menu.merchant_address,
                "service_style": menu.service_style,
                **payload,
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def get_menu_version(self, menu_reference: str, version_number: int) -> dict:
        """Return one exact numbered menu version, including frozen dish content.

        Args:
            menu_reference: Menu identifier the pinned reference belongs to.
            version_number: Numbered version to read, for example 1.

        Returns:
            The version header, publication and withdrawal facts, standing and every dish
            line, or an error when the version is unknown or still a draft.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            number = _require_int(version_number, "version_number")
            version = _find_version(self.config, menu.menu_reference, number)
            if version is None:
                raise Refusal(
                    "version_not_found",
                    f"Menu {menu.menu_reference} has no version {number}.",
                    "version_number",
                )
            if version.status == "draft":
                raise Refusal(
                    "draft_not_publicly_readable",
                    f"Version {number} is an open draft and is not publicly readable.",
                    "version_number",
                )
            return _version_public(self.config, version)
        except Refusal as exc:
            return exc.payload()

    @tool
    def list_menu_versions(self, menu_reference: str, status: Optional[str] = None) -> dict:
        """List every numbered version of the menu in ascending version order.

        Args:
            menu_reference: Menu whose version chain to list.
            status: Optional filter, one of draft, published, superseded or withdrawn.

        Returns:
            The current and open-draft pointers plus summary rows for every matching version.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            if status is not None:
                if not isinstance(status, str) or status not in VERSION_STATUSES:
                    raise Refusal(
                        "invalid_status_filter",
                        "status must be one of draft, published, superseded or withdrawn.",
                        "status",
                    )
            versions = _versions_for(self.config, menu.menu_reference)
            if status is not None:
                versions = [version for version in versions if version.status == status]
            return {
                "menu_reference": menu.menu_reference,
                "current_published_version_number": menu.current_published_version_number,
                "open_draft_version_number": menu.open_draft_version_number,
                "versions": [_version_summary(self.config, version) for version in versions],
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def check_version_standing(self, menu_reference: str, version_number: int) -> dict:
        """Report whether one exact menu version still stands for pinning.

        Args:
            menu_reference: Menu identifier of the pinned reference.
            version_number: Exact version being checked, for example the number on a dinner case.

        Returns:
            The version's status, current flag, pinning verdict, withdrawal facts, replacement
            version and the menu's current published version number.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            number = _require_int(version_number, "version_number")
            version = _find_version(self.config, menu.menu_reference, number)
            if version is None:
                raise Refusal(
                    "version_not_found",
                    f"Menu {menu.menu_reference} has no version {number}.",
                    "version_number",
                )
            if version.status == "draft":
                raise Refusal(
                    "draft_not_publicly_readable",
                    f"Version {number} is an open draft and is not publicly readable.",
                    "version_number",
                )
            return {
                "menu_reference": version.menu_reference,
                "version_number": version.version_number,
                "status": version.status,
                "is_current": _is_current(self.config, version),
                "stands_for_pinning": _is_current(self.config, version),
                "withdrawn_at": version.withdrawn_at,
                "withdrawal_reason_code": version.withdrawal_reason_code,
                "replacement_version_number": version.superseded_by_version_number,
                "current_published_version_number": menu.current_published_version_number,
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def get_dish_recipe(
        self, menu_reference: str, version_number: int, line_reference: str
    ) -> dict:
        """Return the recipe ingredients and ordered steps for one dish line of one version.

        Args:
            menu_reference: Menu identifier of the pinned version.
            version_number: Pinned version number the dish line belongs to.
            line_reference: Dish line reference within that version, for example L3.

        Returns:
            The recipe reference, dish name, diet tags, yield, ordered ingredient lines and
            ordered steps, or an error when the line or recipe is unavailable.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            number = _require_int(version_number, "version_number")
            reference = _require_str(line_reference, "line_reference")
            version = _find_version(self.config, menu.menu_reference, number)
            if version is None:
                raise Refusal(
                    "version_not_found",
                    f"Menu {menu.menu_reference} has no version {number}.",
                    "version_number",
                )
            if version.status == "draft":
                raise Refusal(
                    "draft_not_publicly_readable",
                    f"Version {number} is an open draft and is not publicly readable.",
                    "version_number",
                )
            line = _line_for(self.config, menu.menu_reference, number, reference)
            if line is None:
                raise Refusal(
                    "line_not_found",
                    f"Version {number} has no dish line {reference}.",
                    "line_reference",
                )
            recipe = _recipe_for(self.config, menu.menu_reference, number, reference)
            if recipe is None:
                raise Refusal(
                    "recipe_not_available",
                    f"Dish line {reference} of version {number} has no recipe.",
                    "line_reference",
                )
            return _recipe_public(recipe, version, line)
        except Refusal as exc:
            return exc.payload()

    @tool
    def get_menu_reference_data(self) -> dict:
        """Return the closed catalogues and conventions used by every menu read and write.

        Returns:
            Allergen codes, diet tags, version statuses, withdrawal reasons, service styles,
            day names, currency, price basis, time zone and the allergen declaration note.
        """
        return {
            "allergen_codes": list(ALLERGEN_CODES),
            "diet_tags": list(DIET_TAGS),
            "version_statuses": list(VERSION_STATUSES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "service_styles": list(SERVICE_STYLES),
            "day_of_week_values": list(DAY_NAMES),
            "currency": "USD",
            "price_basis": "per_head",
            "time_zone": TIME_ZONE,
            "allergen_note": (
                "Codes are contains declarations for the dish as written; an empty set means "
                "no code declared, not allergen-free, and no cross-contact or safety claim."
            ),
        }

    @tool
    def get_publish_requirements(self) -> dict:
        """Return the checks a draft must pass before publish_draft_version accepts it.

        Returns:
            The ordered requirement list with explanations, plus the closed allergen, diet and
            withdrawal-reason code sets.
        """
        return {
            "requirements": [
                {
                    "code": "dish_lines_present",
                    "description": "The draft has at least one dish line.",
                },
                {
                    "code": "title_present",
                    "description": "The draft header carries a non-empty title.",
                },
                {
                    "code": "price_positive",
                    "description": "price_per_head_usd is greater than zero with at most two decimals, stored in minor units.",
                },
                {
                    "code": "service_date_present",
                    "description": "The draft header carries a YYYY-MM-DD service date.",
                },
                {
                    "code": "availability_complete",
                    "description": "day_of_week, start_local_time and end_local_time are all set, in America/New_York.",
                },
                {
                    "code": "allergen_codes_declared",
                    "description": "Every dish line carries an explicit allergen_codes array; an empty array records no code declared.",
                },
            ],
            "allergen_codes": list(ALLERGEN_CODES),
            "diet_tags": list(DIET_TAGS),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
        }

    @tool
    def get_draft_version(self, menu_reference: str) -> dict:
        """Read the open draft exactly as it would publish, with a readiness checklist.

        Args:
            menu_reference: Menu whose open draft to read.

        Returns:
            The draft header, source, dish lines and publish_readiness with every unmet
            requirement named, or an error when no draft is open.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            version = _draft_or_refuse(self.config, menu.menu_reference)
            return _draft_public(self.config, version)
        except Refusal as exc:
            return exc.payload()

    @tool
    def list_version_events(
        self, menu_reference: str, version_number: Optional[int]
    ) -> dict:
        """List the append-only version history of the menu.

        Args:
            menu_reference: Menu whose version history to read.
            version_number: Optional version number to narrow the history to; null lists all.

        Returns:
            Event rows in ascending occurrence order with event type, version number,
            occurrence instant, actor and recorded detail.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            if version_number is not None:
                number = _require_int(version_number, "version_number")
                if _find_version(self.config, menu.menu_reference, number) is None:
                    raise Refusal(
                        "version_not_found",
                        f"Menu {menu.menu_reference} has no version {number}.",
                        "version_number",
                    )
            else:
                number = None
            rows = [
                event
                for event in self.config.events.values()
                if event.menu_reference == menu.menu_reference
                and (number is None or event.version_number == number)
            ]
            rows.sort(key=_event_order_key)
            return {
                "menu_reference": menu.menu_reference,
                "events": [
                    {
                        "event_type": event.event_type,
                        "version_number": event.version_number,
                        "occurred_at": event.occurred_at,
                        "actor": event.actor,
                        "detail": event.detail,
                    }
                    for event in rows
                ],
            }
        except Refusal as exc:
            return exc.payload()

    # ----------------------------------------------------------------- writes

    def _commit(self, candidate: MenuBoardState) -> None:
        validate_authoring(self.config.model_dump(), candidate.model_dump(), "tool")
        self.config = candidate

    def _candidate(self) -> MenuBoardState:
        return MenuBoardState(**self.config.model_dump())

    @tool
    def create_draft_version(
        self,
        menu_reference: str,
        change_note: str,
        copy_from_version_number: Optional[int],
    ) -> dict:
        """Open the menu's single editable draft, blank or copied from a numbered version.

        Args:
            menu_reference: Menu to open the draft on, normally bellwether-friday-family-style.
            change_note: Why this version exists; stored on the draft and readable in later reads.
            copy_from_version_number: Version whose header, dish lines and recipes are copied, or
                null to start an empty draft.

        Returns:
            The new draft with its version number, source, dish lines and publish_readiness.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            note = _require_str(change_note, "change_note")
            if menu.open_draft_version_number is not None:
                raise Refusal(
                    "draft_already_open",
                    f"Draft version {menu.open_draft_version_number} is already open on this menu.",
                    "menu_reference",
                    open_draft_version_number=menu.open_draft_version_number,
                )
            candidate = self._candidate()
            target_menu = candidate.menus[menu.menu_reference]
            number = _next_version_number(candidate, menu.menu_reference)
            version = MenuVersion(
                version_key=_version_key(number),
                menu_reference=menu.menu_reference,
                version_number=number,
                status="draft",
                change_note=note,
                source="new",
            )
            if copy_from_version_number is not None:
                source_number = _require_int(copy_from_version_number, "copy_from_version_number")
                source = _find_version(candidate, menu.menu_reference, source_number)
                if source is None:
                    raise Refusal(
                        "copy_source_not_found",
                        f"Menu {menu.menu_reference} has no version {source_number} to copy.",
                        "copy_from_version_number",
                    )
                version.title = source.title
                version.service_date = source.service_date
                version.availability = (
                    source.availability.model_copy() if source.availability is not None else None
                )
                version.price_minor_units = source.price_minor_units
                version.source = f"copied_from_version_{source_number}"
                highest_line = 0
                for line in _lines_for(candidate, menu.menu_reference, source_number):
                    copied_line = line.model_copy(
                        update={
                            "line_key": f"{_version_key(number)}::{line.line_reference}",
                            "version_number": number,
                        }
                    )
                    candidate.dish_lines[copied_line.line_key] = copied_line
                    match = re.fullmatch(r"L([0-9]+)", line.line_reference)
                    if match:
                        highest_line = max(highest_line, int(match.group(1)))
                    recipe = _recipe_for(
                        candidate, menu.menu_reference, source_number, line.line_reference
                    )
                    if recipe is not None:
                        copied_recipe = recipe.model_copy(
                            update={
                                "recipe_reference": f"recipe-v{number}-{line.line_reference}",
                                "version_number": number,
                            }
                        )
                        candidate.recipes[copied_recipe.recipe_reference] = copied_recipe
                version.next_line_number = highest_line + 1
            candidate.versions[version.version_key] = version
            target_menu.open_draft_version_number = number
            _append_event(candidate, "draft_created", number, note)
            self._commit(candidate)
            return _draft_public(self.config, self.config.versions[version.version_key])
        except Refusal as exc:
            return exc.payload()

    @tool
    def update_draft_header(
        self,
        menu_reference: str,
        title: Optional[str] = None,
        service_date: Optional[str] = None,
        availability: Optional[dict] = None,
        price_per_head_usd: Optional[float] = None,
        service_style: Optional[str] = None,
    ) -> dict:
        """Set the open draft's title, service date, service window or USD per-head price.

        Args:
            menu_reference: Menu whose open draft is edited.
            title: New menu title; omit to keep the current title.
            service_date: Local service date as YYYY-MM-DD, for example 2026-07-24.
            availability: Service window {day_of_week, start_local_time, end_local_time} with a
                lowercase day name and HH:MM local times, end after start.
            price_per_head_usd: Positive USD price per head with at most two decimals.
            service_style: Service style, currently only family_style.

        Returns:
            The updated draft header with its dish lines and publish_readiness.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            candidate = self._candidate()
            version = _draft_or_refuse(candidate, menu.menu_reference)
            changed = False
            if title is not None:
                version.title = _require_str(title, "title")
                changed = True
            if service_date is not None:
                version.service_date = _parse_date_strict(service_date)
                changed = True
            if availability is not None:
                version.availability = _validate_availability(availability)
                changed = True
            if price_per_head_usd is not None:
                version.price_minor_units = _validate_price(price_per_head_usd)
                changed = True
            if service_style is not None:
                if not isinstance(service_style, str) or service_style not in SERVICE_STYLES:
                    raise Refusal(
                        "invalid_service_style",
                        "service_style must be family_style.",
                        "service_style",
                    )
                candidate.menus[menu.menu_reference].service_style = service_style
                changed = True
            if changed:
                _append_event(
                    candidate, "draft_updated", version.version_number, version.change_note
                )
            self._commit(candidate)
            return _draft_public(self.config, self.config.versions[version.version_key])
        except Refusal as exc:
            return exc.payload()

    @tool
    def add_dish_line(
        self,
        menu_reference: str,
        section: str,
        dish_name: str,
        description: str,
        allergen_codes: List[str],
        diet_tags: List[str],
        variant_of_line_reference: Optional[str],
    ) -> dict:
        """Add one dish line, with its allergen codes and diet tags, to the open draft.

        Args:
            menu_reference: Menu whose open draft receives the line.
            section: Course grouping label such as To Begin, Mains, Sides or To Finish.
            dish_name: Published name of the dish.
            description: Short published description; may be an empty string.
            allergen_codes: Explicit contains declarations from gluten, dairy, tree_nut; [] records
                no code declared.
            diet_tags: Menu attributes from vegetarian, gluten_free; [] for none.
            variant_of_line_reference: Existing ordinary line this dish is a variant of, or null.

        Returns:
            The created dish line, the draft's line count and its publish_readiness.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            candidate = self._candidate()
            version = _draft_or_refuse(candidate, menu.menu_reference)
            section_value = _require_str(section, "section")
            name_value = _require_str(dish_name, "dish_name")
            description_value = _require_str(description, "description", allow_empty=True)
            allergens = _validate_allergen_codes(allergen_codes)
            diets = _validate_diet_tags(diet_tags)
            lines = _lines_for(candidate, menu.menu_reference, version.version_number)
            next_number = _next_line_number(version, lines)
            line_reference = f"L{next_number}"
            if variant_of_line_reference is not None:
                variant = _require_str(variant_of_line_reference, "variant_of_line_reference")
            else:
                variant = None
            _check_variant_target(candidate, version, line_reference, variant)
            line = DishLine(
                line_key=f"{version.version_key}::{line_reference}",
                menu_reference=menu.menu_reference,
                version_number=version.version_number,
                line_reference=line_reference,
                position=len(lines) + 1,
                section=section_value,
                dish_name=name_value,
                description=description_value,
                allergen_codes=allergens,
                diet_tags=diets,
                variant_of_line_reference=variant,
            )
            candidate.dish_lines[line.line_key] = line
            version.next_line_number = next_number + 1
            _append_event(candidate, "draft_updated", version.version_number, version.change_note)
            self._commit(candidate)
            return {
                "menu_reference": menu.menu_reference,
                "version_number": version.version_number,
                "dish_line": _line_public(self.config, self.config.dish_lines[line.line_key]),
                "dish_line_count": len(
                    _lines_for(self.config, menu.menu_reference, version.version_number)
                ),
                "publish_readiness": _readiness(
                    self.config, self.config.versions[version.version_key]
                ),
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def update_dish_line(
        self,
        menu_reference: str,
        line_reference: str,
        section: Optional[str] = None,
        dish_name: Optional[str] = None,
        description: Optional[str] = None,
        allergen_codes: Optional[List[str]] = None,
        diet_tags: Optional[List[str]] = None,
        variant_of_line_reference: Optional[str] = _UNSET,
    ) -> dict:
        """Correct one dish line of the open draft before the version is frozen.

        Args:
            menu_reference: Menu whose open draft is edited.
            line_reference: Line to correct, for example L3, as read from get_draft_version.
            section: New section label; omit to keep the current one.
            dish_name: New dish name; omit to keep the current one.
            description: New description, or an empty string to clear it.
            allergen_codes: Replacement contains set from gluten, dairy, tree_nut; [] records no
                code declared; omit to keep the current set.
            diet_tags: Replacement diet tags from vegetarian, gluten_free; [] clears them.
            variant_of_line_reference: New variant target line reference, null to clear the link;
                omit (leave unset) to keep the current link.

        Returns:
            The updated dish line and the draft's publish_readiness.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            reference = _require_str(line_reference, "line_reference")
            candidate = self._candidate()
            version = _draft_or_refuse(candidate, menu.menu_reference)
            line = _line_for(candidate, menu.menu_reference, version.version_number, reference)
            if line is None:
                raise Refusal(
                    "line_not_found",
                    f"The open draft has no dish line {reference}.",
                    "line_reference",
                )
            if section is not None:
                line.section = _require_str(section, "section")
            if dish_name is not None:
                line.dish_name = _require_str(dish_name, "dish_name")
            if description is not None:
                line.description = _require_str(description, "description", allow_empty=True)
            if allergen_codes is not None:
                line.allergen_codes = _validate_allergen_codes(allergen_codes)
            if diet_tags is not None:
                line.diet_tags = _validate_diet_tags(diet_tags)
            if variant_of_line_reference != _UNSET:
                if variant_of_line_reference is None:
                    line.variant_of_line_reference = None
                else:
                    target = _require_str(
                        variant_of_line_reference, "variant_of_line_reference"
                    )
                    _check_variant_target(candidate, version, reference, target)
                    line.variant_of_line_reference = target
            _append_event(candidate, "draft_updated", version.version_number, version.change_note)
            self._commit(candidate)
            return {
                "menu_reference": menu.menu_reference,
                "version_number": version.version_number,
                "dish_line": _line_public(self.config, self.config.dish_lines[line.line_key]),
                "publish_readiness": _readiness(
                    self.config, self.config.versions[version.version_key]
                ),
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def remove_dish_line(self, menu_reference: str, line_reference: str) -> dict:
        """Remove one dish line and its recipe from the open draft, renumbering positions.

        Args:
            menu_reference: Menu whose open draft is edited.
            line_reference: Line to remove, for example L6.

        Returns:
            The removed reference, whether a recipe was removed, the remaining line references,
            the line count and the draft's publish_readiness.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            reference = _require_str(line_reference, "line_reference")
            candidate = self._candidate()
            version = _draft_or_refuse(candidate, menu.menu_reference)
            line = _line_for(candidate, menu.menu_reference, version.version_number, reference)
            if line is None:
                raise Refusal(
                    "line_not_found",
                    f"The open draft has no dish line {reference}.",
                    "line_reference",
                )
            recipe = _recipe_for(candidate, menu.menu_reference, version.version_number, reference)
            removed_recipe = recipe is not None
            if recipe is not None:
                del candidate.recipes[recipe.recipe_reference]
            del candidate.dish_lines[line.line_key]
            remaining = _lines_for(candidate, menu.menu_reference, version.version_number)
            for position, row in enumerate(remaining, start=1):
                row.position = position
                if row.variant_of_line_reference == reference:
                    row.variant_of_line_reference = None
            _append_event(candidate, "draft_updated", version.version_number, version.change_note)
            self._commit(candidate)
            return {
                "menu_reference": menu.menu_reference,
                "version_number": version.version_number,
                "removed_line_reference": reference,
                "removed_recipe": removed_recipe,
                "remaining_line_references": [row.line_reference for row in remaining],
                "dish_line_count": len(remaining),
                "publish_readiness": _readiness(
                    self.config, self.config.versions[version.version_key]
                ),
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def set_dish_recipe(
        self,
        menu_reference: str,
        line_reference: str,
        ingredients: List[str],
        steps: List[str],
        yield_text: Optional[str],
    ) -> dict:
        """Attach or replace the recipe on one dish line of the open draft.

        Args:
            menu_reference: Menu whose open draft is edited.
            line_reference: Draft line receiving the recipe, for example L3.
            ingredients: Ordered plain-text ingredient lines; at least one.
            steps: Ordered step texts; positions are assigned from array order starting at 1.
            yield_text: Optional yield text such as 12 servings; null when not supplied.

        Returns:
            The stored recipe as get_dish_recipe returns it after publication, plus the draft's
            publish_readiness.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            reference = _require_str(line_reference, "line_reference")
            candidate = self._candidate()
            version = _draft_or_refuse(candidate, menu.menu_reference)
            line = _line_for(candidate, menu.menu_reference, version.version_number, reference)
            if line is None:
                raise Refusal(
                    "line_not_found",
                    f"The open draft has no dish line {reference}.",
                    "line_reference",
                )
            if not isinstance(ingredients, list) or not ingredients:
                raise Refusal(
                    "invalid_ingredients",
                    "ingredients must be a non-empty array of plain-text lines.",
                    "ingredients",
                )
            clean_ingredients: List[str] = []
            for item in ingredients:
                clean_ingredients.append(_require_str(item, "ingredients"))
            if not isinstance(steps, list) or not steps:
                raise Refusal(
                    "invalid_steps",
                    "steps must be a non-empty array of step texts.",
                    "steps",
                )
            clean_steps: List[RecipeStep] = []
            for index, item in enumerate(steps, start=1):
                clean_steps.append(RecipeStep(position=index, text=_require_str(item, "steps")))
            if yield_text is not None:
                yield_value: Optional[str] = _require_str(yield_text, "yield_text", allow_empty=True)
            else:
                yield_value = None
            existing = _recipe_for(candidate, menu.menu_reference, version.version_number, reference)
            if existing is not None:
                del candidate.recipes[existing.recipe_reference]
            recipe = Recipe(
                recipe_reference=f"recipe-v{version.version_number}-{reference}",
                menu_reference=menu.menu_reference,
                version_number=version.version_number,
                line_reference=reference,
                dish_name=line.dish_name,
                yield_text=yield_value,
                ingredients=clean_ingredients,
                steps=clean_steps,
            )
            candidate.recipes[recipe.recipe_reference] = recipe
            _append_event(candidate, "draft_updated", version.version_number, version.change_note)
            self._commit(candidate)
            stored = self.config.recipes[recipe.recipe_reference]
            stored_line = _line_for(
                self.config, menu.menu_reference, version.version_number, reference
            )
            payload = _recipe_public(
                stored, self.config.versions[version.version_key], stored_line
            )
            payload.pop("version_status", None)
            payload["publish_readiness"] = _readiness(
                self.config, self.config.versions[version.version_key]
            )
            return payload
        except Refusal as exc:
            return exc.payload()

    @tool
    def discard_draft(self, menu_reference: str) -> dict:
        """Discard the open draft, releasing its version number and deleting its content.

        Args:
            menu_reference: Menu whose open draft is discarded.

        Returns:
            The discarded version number, the menu's current published version number and its
            open draft pointer, which is null after the call.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            candidate = self._candidate()
            version = _draft_or_refuse(candidate, menu.menu_reference)
            for line in _lines_for(candidate, menu.menu_reference, version.version_number):
                del candidate.dish_lines[line.line_key]
            for recipe in [
                row
                for row in candidate.recipes.values()
                if row.menu_reference == menu.menu_reference
                and row.version_number == version.version_number
            ]:
                del candidate.recipes[recipe.recipe_reference]
            del candidate.versions[version.version_key]
            target_menu = candidate.menus[menu.menu_reference]
            target_menu.open_draft_version_number = None
            _append_event(candidate, "draft_discarded", version.version_number, version.change_note)
            self._commit(candidate)
            return {
                "menu_reference": menu.menu_reference,
                "discarded_version_number": version.version_number,
                "current_published_version_number": self.config.menus[
                    menu.menu_reference
                ].current_published_version_number,
                "open_draft_version_number": None,
            }
        except Refusal as exc:
            return exc.payload()

    @tool
    def publish_draft_version(self, menu_reference: str) -> dict:
        """Freeze the open draft as the menu's next numbered published version.

        Args:
            menu_reference: Menu whose open draft is published.

        Returns:
            The published version with its frozen dish lines and publication stamps, or an error
            listing the unmet publish requirements when the draft is incomplete.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            candidate = self._candidate()
            version = _draft_or_refuse(candidate, menu.menu_reference)
            readiness = _readiness(candidate, version)
            if not readiness["ready"]:
                raise Refusal(
                    "publish_requirements_unmet",
                    "The draft does not meet the publish requirements.",
                    "missing",
                    missing=readiness["missing"],
                )
            earlier = [
                row
                for row in _versions_for(candidate, menu.menu_reference)
                if row.version_number < version.version_number
            ]
            version.status = "published"
            version.published_at = _local_now(candidate)
            version.published_by = "menu_editor"
            version.supersedes_version_number = (
                max(row.version_number for row in earlier) if earlier else None
            )
            version.superseded_by_version_number = None
            target_menu = candidate.menus[menu.menu_reference]
            target_menu.open_draft_version_number = None
            target_menu.current_published_version_number = version.version_number
            superseded: List[MenuVersion] = []
            for row in earlier:
                if row.status == "published":
                    row.status = "superseded"
                    row.superseded_by_version_number = version.version_number
                    superseded.append(row)
                elif row.status == "withdrawn" and row.superseded_by_version_number is None:
                    row.superseded_by_version_number = version.version_number
            _append_event(
                candidate, "version_published", version.version_number, version.change_note
            )
            for row in superseded:
                _append_event(
                    candidate,
                    "version_superseded",
                    row.version_number,
                    f"Superseded by version {version.version_number}",
                )
            self._commit(candidate)
            return _version_public(self.config, self.config.versions[version.version_key])
        except Refusal as exc:
            return exc.payload()

    @tool
    def withdraw_menu_version(
        self, menu_reference: str, version_number: int, withdrawal_reason_code: str
    ) -> dict:
        """Withdraw a published or superseded version so it no longer stands for pinning.

        Args:
            menu_reference: Menu owning the version to withdraw.
            version_number: Published or superseded version to withdraw, for example the number a
                dinner case pinned.
            withdrawal_reason_code: One of incorrect_price, incorrect_allergen_declaration,
                dish_discontinued or service_cancelled.

        Returns:
            The withdrawn version summary with its reason, replacement version and the menu's
            current published version number; its content stays readable.
        """
        try:
            menu = _find_menu(self.config, menu_reference)
            number = _require_int(version_number, "version_number")
            if (
                not isinstance(withdrawal_reason_code, str)
                or withdrawal_reason_code not in WITHDRAWAL_REASON_CODES
            ):
                raise Refusal(
                    "invalid_withdrawal_reason",
                    "withdrawal_reason_code must be one of "
                    + ", ".join(WITHDRAWAL_REASON_CODES)
                    + ".",
                    "withdrawal_reason_code",
                )
            candidate = self._candidate()
            version = _find_version(candidate, menu.menu_reference, number)
            if version is None:
                raise Refusal(
                    "version_not_found",
                    f"Menu {menu.menu_reference} has no version {number}.",
                    "version_number",
                )
            if version.status == "withdrawn":
                raise Refusal(
                    "already_withdrawn",
                    f"Version {number} was already withdrawn.",
                    "version_number",
                )
            if version.status == "draft":
                raise Refusal(
                    "version_not_published",
                    f"Version {number} is a draft and cannot be withdrawn.",
                    "version_number",
                )
            version.status = "withdrawn"
            version.withdrawn_at = _local_now(candidate)
            version.withdrawal_reason_code = withdrawal_reason_code
            target_menu = candidate.menus[menu.menu_reference]
            if target_menu.current_published_version_number == number:
                target_menu.current_published_version_number = None
            _append_event(
                candidate,
                "version_withdrawn",
                number,
                f"Withdrawn: {withdrawal_reason_code}",
            )
            self._commit(candidate)
            stored = self.config.versions[version.version_key]
            return {
                "menu_reference": stored.menu_reference,
                "version_number": stored.version_number,
                "status": stored.status,
                "is_current": False,
                "withdrawn_at": stored.withdrawn_at,
                "withdrawal_reason_code": stored.withdrawal_reason_code,
                "superseded_by_version_number": stored.superseded_by_version_number,
                "replacement_version_number": stored.superseded_by_version_number,
                "current_published_version_number": self.config.menus[
                    menu.menu_reference
                ].current_published_version_number,
                "content_still_readable": True,
            }
        except Refusal as exc:
            return exc.payload()


TOOL_CLASS = MenuBoard
