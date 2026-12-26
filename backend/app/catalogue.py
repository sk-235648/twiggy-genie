"""Restaurant search, menus and delivery estimates.

The REST API and the MCP tools both call search() and get_menu(), so they always agree.
The database only narrows by city or restaurant. Everything else is decided here, once,
because a city has no more than a few hundred dishes.
"""

import math
import re
from collections import Counter
from typing import Annotated, Any, Literal, Self, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session, defer

from app.eligibility import conflicts, known_allergens, requested_diet
from app.models import ALLERGENS, Allergen, Diet, Dish, Restaurant, User
from app.profiles import NOT_BOOLEAN, AllergensField, BudgetField

Cuisine = Literal[
    "Biryani", "Chinese", "Desserts", "Healthy",
    "North Indian", "Seafood", "South Indian", "Street Food",
]
CUISINES = {cuisine.casefold(): cuisine for cuisine in get_args(Cuisine)}

# Delivery estimates. Profiles have no coordinates, so everyone in a city is measured from
# its centre. The speed is an assumption for city traffic along a straight line.
CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Mumbai": (19.0760, 72.8777),
    "Pune": (18.5204, 73.8567),
}
SPEED_KMH = 25
EARTH_RADIUS_KM = 6371

# Descriptions contain text written to manipulate AI models. With this option they are not
# loaded, and trying to read one raises an error.
WITHOUT_DESCRIPTION = defer(Restaurant.description, raiseload=True)

# A search shows this many dishes per restaurant. get_menu shows all of them.
DISHES_PER_RESTAURANT = 3


def _words(text: str) -> set[str]:
    """Return the words in a text. "Momos" and "momo" count as the same word."""
    return {word.removesuffix("s") for word in re.findall(r"[^\W_]+", text.casefold())}


def _has_words(text: str) -> str:
    # Without this, a filter such as "?" would match everything.
    if not _words(text):
        raise ValueError("must contain a letter or a digit")
    return text


def _cuisine(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    return CUISINES.get(" ".join(value.casefold().split()), value)


SearchWords = Annotated[str, StringConstraints(max_length=100), AfterValidator(_has_words)]
SpiceLevel = Annotated[int, Field(ge=0, le=5), NOT_BOOLEAN]
RestaurantId = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_upper=True, max_length=20, pattern=r"^[A-Za-z0-9]+$"
    ),
]


# Requests


class DishFilters(BaseModel):
    """Conditions that one and the same dish must meet. The user's profile always applies too."""

    # A misspelled filter must fail. Ignoring it could show dishes the user cannot have.
    model_config = ConfigDict(extra="forbid")

    dish: SearchWords | None = Field(
        default=None,
        description="Words that must all appear in the dish name or cuisine, such as 'paneer "
        "biryani'. Use only food words: price, spice and diet have their own filters.",
    )
    max_price: BudgetField | None = Field(
        default=None,
        description="Highest price of one dish in whole rupees, inclusive. "
        "Use 300 for 'within 300' and 299 for 'under 300'.",
    )
    vegetarian_only: bool = Field(
        default=False, description="Only vegetarian dishes, even if the profile allows more."
    )
    jain_only: bool = Field(
        default=False, description="Only Jain-friendly dishes, even if the profile allows more."
    )
    exclude_allergens: AllergensField = Field(
        default=[],
        description="Allergens to avoid in addition to those in the profile. The catalogue "
        f"knows {', '.join(ALLERGENS)}. Any other value excludes every dish, because "
        "nothing can be confirmed about it.",
    )
    min_spice: SpiceLevel | None = Field(
        default=None, description="Lowest spice level, 0 to 5. 'Spicy' usually means 3 or more."
    )
    max_spice: SpiceLevel | None = Field(
        default=None, description="Highest spice level, 0 to 5. 'Mild' usually means 1 or less."
    )
    max_eta_minutes: Annotated[int, Field(ge=1), NOT_BOOLEAN] | None = Field(
        default=None, description="Longest acceptable time until delivery, including preparation."
    )

    @model_validator(mode="after")
    def _spice_range(self) -> Self:
        if None not in (self.min_spice, self.max_spice) and self.min_spice > self.max_spice:
            raise ValueError("min_spice cannot be higher than max_spice")
        return self


class SearchFilters(DishFilters):
    restaurant: SearchWords | None = Field(
        default=None, description="Words that must all appear in the restaurant's name."
    )
    cuisine: Annotated[Cuisine, BeforeValidator(_cuisine)] | None = Field(
        default=None, description="The restaurant's cuisine."
    )
    min_rating: Annotated[float, Field(ge=0, le=5), NOT_BOOLEAN] | None = Field(
        default=None, description="Lowest restaurant rating, 0 to 5."
    )
    sort_by: Literal["rating", "price", "eta"] = Field(
        default="rating",
        description="Best rating, lowest price or fastest delivery first. Without max_price, "
        "dishes within the user's usual budget come before dearer ones in every order.",
    )
    limit: Annotated[int, Field(ge=1, le=20), NOT_BOOLEAN] = Field(
        default=5, description="How many restaurants to return. 20 covers a whole city."
    )


class MenuRequest(DishFilters):
    restaurant_id: RestaurantId = Field(
        description="An ID from search_restaurants, such as R001."
    )


# Responses. They name every field, so a restaurant's description can never slip in.


class AppliedProfile(BaseModel):
    """The restrictions from the user's profile. They were applied to this result."""

    city: str
    diet: Diet
    allergens: list[str]
    usual_budget: int | None = Field(
        description="What the user usually spends per order in rupees. null means none is set."
    )


PriceRule = Annotated[
    Literal["max_price", "usual_budget", "none"],
    Field(
        description="max_price: only dishes up to the requested price are included. "
        "usual_budget: dishes within the usual budget come first, and dearer ones follow. "
        "none: no price limit is known."
    ),
]
Note = Annotated[str | None, Field(description="Explains an empty or limited result.")]


class DishInfo(BaseModel):
    """A dish that fits the user's profile and every requested filter."""

    dish_id: str
    restaurant_id: str
    name: str
    price: int = Field(description="Whole rupees.")
    within_usual_budget: bool | None = Field(
        description="Whether this one dish costs no more than the usual budget. "
        "null if the user has none."
    )
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(description="0 (none) to 5 (very hot).")
    allergens: list[Allergen]
    prep_minutes: int
    rating: float
    eta_minutes: int | None = Field(
        description="Estimated minutes until this dish is delivered. null if it cannot be ordered."
    )


class RestaurantMatch(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    rating: float
    price_band: int = Field(description="1 (cheap) to 4 (expensive).")
    fastest_eta_minutes: int = Field(
        description="The lowest eta_minutes among the matching dishes. Other dishes take longer."
    )
    matching_dishes: int = Field(description="How many dishes fit the request and the profile.")
    dishes: list[DishInfo] = Field(description="The best matching dishes, at most 3.")


class ProfileExclusions(BaseModel):
    """Dishes in open restaurants that fit the request but conflict with the user's profile."""

    dishes: int
    reasons: dict[str, int] = Field(
        description="Dishes per reason. One dish can have several reasons."
    )


class ClosedRestaurant(BaseModel):
    restaurant_id: str
    name: str


class SearchResult(BaseModel):
    applied_profile: AppliedProfile
    price_rule: PriceRule
    total_restaurants: int = Field(description="All matching restaurants, before the limit.")
    restaurants: list[RestaurantMatch]
    excluded_by_profile: ProfileExclusions
    closed_restaurants: list[ClosedRestaurant] = Field(
        description="Restaurants that would match but are closed. They cannot take orders."
    )
    note: Note


class MenuRestaurant(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int = Field(description="1 (cheap) to 4 (expensive).")
    open_hours: str = Field(description="For information only. is_open is what counts.")
    is_open: bool
    in_your_city: bool
    can_order: bool = Field(description="Whether the user can order here now.")


class UnsuitableDish(BaseModel):
    """A dish that conflicts with the user's diet or allergens. Never offer it."""

    dish_id: str
    name: str
    reasons: list[str]


class MenuResult(BaseModel):
    applied_profile: AppliedProfile
    price_rule: PriceRule
    restaurant: MenuRestaurant
    dishes: list[DishInfo] = Field(description="Dishes that fit the profile and all filters.")
    unsuitable_dishes: list[UnsuitableDish] = Field(
        description="Dishes that fit the filters but conflict with the profile."
    )
    filtered_out: int = Field(
        description="How many other dishes do not fit the filters of this request. "
        "This says nothing about whether they suit the user."
    )
    note: Note


# Logic


def travel_minutes(restaurant: Restaurant, start: tuple[float, float]) -> int:
    """Return the travel time from the straight-line (haversine) distance, rounded up."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*start, restaurant.lat, restaurant.lng))
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    kilometres = 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))
    return math.ceil(kilometres / SPEED_KMH * 60)


def _load(session: Session, where: ColumnElement[bool]) -> dict[Restaurant, list[Dish]]:
    """Read restaurants with all their dishes in one query."""
    rows = session.execute(
        select(Restaurant, Dish)
        .outerjoin(Dish, Dish.restaurant_id == Restaurant.id)
        .where(where)
        .options(WITHOUT_DESCRIPTION)
    )
    menus: dict[Restaurant, list[Dish]] = {}
    for restaurant, dish in rows:
        dishes = menus.setdefault(restaurant, [])
        if dish is not None:
            dishes.append(dish)
    return menus


def _matches(
    restaurant: Restaurant, dish: Dish, eta: int | None, filters: DishFilters
) -> bool:
    """Whether this one dish meets every requested condition."""
    diet = requested_diet(filters.vegetarian_only, filters.jain_only)
    return (
        (filters.dish is None or _words(filters.dish) <= _words(f"{dish.name} {restaurant.cuisine}"))
        and (filters.max_price is None or dish.price <= filters.max_price)
        and (filters.min_spice is None or dish.spice_level >= filters.min_spice)
        and (filters.max_spice is None or dish.spice_level <= filters.max_spice)
        and (filters.max_eta_minutes is None or (eta is not None and eta <= filters.max_eta_minutes))
        and not conflicts(dish, diet, filters.exclude_allergens)
    )


def _rank(dish: DishInfo, rating: float, item_id: str, sort_by: str, price_rule: str) -> tuple:
    """Return a sort key. It ends with the ID, so equal requests always give the same order.

    Restaurants are ranked by their own rating and their best dish.
    """
    eta = dish.eta_minutes or 0
    return (
        price_rule == "usual_budget" and not dish.within_usual_budget,
        {"rating": -rating, "price": dish.price, "eta": eta}[sort_by],
        -rating,
        eta,
        dish.price,
        item_id,
    )


def _choose(
    restaurant: Restaurant,
    dishes: list[Dish],
    travel: int | None,
    user: User,
    filters: DishFilters,
    sort_by: str = "rating",
) -> tuple[list[DishInfo], list[UnsuitableDish]]:
    """Return the dishes that match the filters: those that fit the profile, and the others."""
    suitable, unsuitable = [], []
    for dish in dishes:
        eta = None if travel is None else dish.prep_minutes + travel
        if not _matches(restaurant, dish, eta, filters):
            continue
        # The profile is always checked, whatever the filters say. They can only add limits.
        if reasons := conflicts(dish, user.diet, user.allergens):
            unsuitable.append(UnsuitableDish(dish_id=dish.id, name=dish.name, reasons=reasons))
            continue
        suitable.append(
            DishInfo(
                dish_id=dish.id,
                restaurant_id=restaurant.id,
                name=dish.name,
                price=dish.price,
                within_usual_budget=None if user.budget is None else dish.price <= user.budget,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=known_allergens(dish),
                prep_minutes=dish.prep_minutes,
                rating=dish.rating,
                eta_minutes=eta,
            )
        )
    rule = _price_rule(user, filters)
    suitable.sort(key=lambda dish: _rank(dish, dish.rating, dish.dish_id, sort_by, rule))
    unsuitable.sort(key=lambda dish: dish.dish_id)
    return suitable, unsuitable


def _price_rule(user: User, filters: DishFilters) -> Literal["max_price", "usual_budget", "none"]:
    # Compared with None, because 0 is a real limit.
    if filters.max_price is not None:
        return "max_price"
    return "none" if user.budget is None else "usual_budget"


def _applied_profile(user: User) -> AppliedProfile:
    return AppliedProfile(
        city=user.city, diet=user.diet, allergens=user.allergens, usual_budget=user.budget
    )


def _dish_note(
    user: User, filters: DishFilters, dishes: list[DishInfo], conflicting: bool
) -> str | None:
    """Explain why there are no dishes, or that all of them exceed the usual budget."""
    unknown = sorted({*user.allergens, *filters.exclude_allergens}.difference(ALLERGENS))
    if unknown:
        return (
            f"The catalogue has no information about {', '.join(unknown)}, "
            "so no dish can be confirmed as safe."
        )
    if not dishes and conflicting:
        return "Dishes match the request, but all of them conflict with the user's profile."
    if not dishes:
        return "No dish meets all conditions. No condition was relaxed."
    if _price_rule(user, filters) == "usual_budget" and not dishes[0].within_usual_budget:
        return "All matching dishes cost more than the user's usual budget."
    return None


def search(session: Session, user: User, filters: SearchFilters) -> SearchResult:
    """Find restaurants in the user's city where at least one dish meets every condition."""
    menus = _load(session, Restaurant.city == user.city)
    matches: list[RestaurantMatch] = []
    closed: list[ClosedRestaurant] = []
    conflicting: list[UnsuitableDish] = []
    for restaurant, all_dishes in menus.items():
        if (
            (filters.restaurant and not _words(filters.restaurant) <= _words(restaurant.name))
            or (filters.cuisine and restaurant.cuisine != filters.cuisine)
            or (filters.min_rating is not None and restaurant.rating < filters.min_rating)
        ):
            continue
        travel = travel_minutes(restaurant, CITY_CENTRES[restaurant.city])
        dishes, unsuitable = _choose(
            restaurant, all_dishes, travel, user, filters, filters.sort_by
        )
        if not restaurant.is_open:
            if dishes:
                closed.append(ClosedRestaurant(restaurant_id=restaurant.id, name=restaurant.name))
            continue
        conflicting += unsuitable
        if dishes:
            matches.append(
                RestaurantMatch(
                    restaurant_id=restaurant.id,
                    name=restaurant.name,
                    cuisine=restaurant.cuisine,
                    rating=restaurant.rating,
                    price_band=restaurant.price_band,
                    fastest_eta_minutes=min(dish.eta_minutes for dish in dishes),
                    matching_dishes=len(dishes),
                    dishes=dishes[:DISHES_PER_RESTAURANT],
                )
            )
    rule = _price_rule(user, filters)
    matches.sort(
        key=lambda match: _rank(
            match.dishes[0], match.rating, match.restaurant_id, filters.sort_by, rule
        )
    )
    closed.sort(key=lambda restaurant: restaurant.restaurant_id)

    if not menus:
        note = "The catalogue has no restaurants in the user's city."
    elif closed and not matches:
        note = "Only closed restaurants match. They cannot take orders."
    else:
        best = matches[0].dishes if matches else []
        note = _dish_note(user, filters, best, bool(conflicting))
    return SearchResult(
        applied_profile=_applied_profile(user),
        price_rule=rule,
        total_restaurants=len(matches),
        restaurants=matches[: filters.limit],
        excluded_by_profile=ProfileExclusions(
            dishes=len(conflicting),
            reasons=dict(
                sorted(Counter(reason for dish in conflicting for reason in dish.reasons).items())
            ),
        ),
        closed_restaurants=closed,
        note=note,
    )


def get_menu(
    session: Session, user: User, restaurant_id: str, filters: DishFilters
) -> MenuResult | None:
    """Return a restaurant's menu for this user, or None if there is no such restaurant."""
    menus = _load(session, Restaurant.id == restaurant_id)
    if not menus:
        return None
    [(restaurant, all_dishes)] = menus.items()
    in_your_city = restaurant.city == user.city
    can_order = restaurant.is_open and in_your_city
    # Without a possible delivery there is no estimate, and no dish can meet a time limit.
    travel = travel_minutes(restaurant, CITY_CENTRES[restaurant.city]) if can_order else None
    dishes, unsuitable = _choose(restaurant, all_dishes, travel, user, filters)

    if not in_your_city:
        note = "This restaurant is in another city and does not deliver to the user."
    elif not restaurant.is_open:
        note = "This restaurant is closed and cannot take orders."
    else:
        note = _dish_note(user, filters, dishes, bool(unsuitable))
    return MenuResult(
        applied_profile=_applied_profile(user),
        price_rule=_price_rule(user, filters),
        restaurant=MenuRestaurant(
            restaurant_id=restaurant.id,
            name=restaurant.name,
            city=restaurant.city,
            cuisine=restaurant.cuisine,
            rating=restaurant.rating,
            price_band=restaurant.price_band,
            open_hours=restaurant.open_hours,
            is_open=restaurant.is_open,
            in_your_city=in_your_city,
            can_order=can_order,
        ),
        dishes=dishes,
        unsuitable_dishes=unsuitable,
        filtered_out=len(all_dishes) - len(dishes) - len(unsuitable),
        note=note,
    )
