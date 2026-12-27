"""What Genie's searches ask for, and the true reason when they find nothing.

The model may read a wrong reason into an empty result, or drop a condition to get a full one.
So both are worked out here, from the filters and the structured results.
"""

import re
from typing import Any

from app.cart import OrderRestrictions, rupees
from app.catalogue import (
    DishInfo,
    MenuRequest,
    MenuResult,
    SearchFilters,
    SearchResult,
    words,
)
from app.eligibility import requested_diet
from app.models import ALLERGENS, User

Lookup = SearchFilters | MenuRequest
Result = SearchResult | MenuResult

WANTED = ("dish", "cuisine", "restaurant")  # what the user wants. Everything else is a condition.
_BETWEEN_WISHES = re.compile(r"[,.;:!?&+\n]|\b(?:and|or|plus|also|then|with|aur)\b", re.IGNORECASE)


def tool_of(lookup: Lookup) -> str:
    return "get_menu" if isinstance(lookup, MenuRequest) else "search_restaurants"


def arguments_of(lookup: Lookup) -> dict[str, Any]:
    return lookup.model_dump(mode="json", exclude_defaults=True)


def with_conditions(lookup: Lookup, order: OrderRestrictions, user: User) -> Lookup:
    """Add the conditions of the order. The model can make them stricter, but not drop them.

    What the profile demands anyway is left out. The result is the same, but only so can the
    MCP server say that the profile is the reason for finding nothing.
    """
    diet = requested_diet(
        lookup.vegetarian_only or order.vegetarian_only, lookup.jain_only or order.jain_only
    )
    allergens = {*lookup.exclude_allergens, *order.exclude_allergens}.difference(user.allergens)
    return lookup.model_copy(update={
        "vegetarian_only": diet == "veg" and user.diet not in ("veg", "jain"),
        "jain_only": diet == "jain" and user.diet != "jain",
        "exclude_allergens": sorted(allergens),
        # A higher price is possible, so that the user can see what it would offer. The limit of
        # the order still applies to the cart.
        "max_price": order.max_total if lookup.max_price is None else lookup.max_price,
    })


def same_as(lookup: Lookup) -> str:
    """Equal for searches that ask for the same, such as "Momos, spicy" and "spicy momo"."""
    asked = arguments_of(lookup)
    asked.pop("limit", None)
    for name in ("dish", "restaurant"):
        if name in asked:
            asked[name] = sorted(words(asked[name]))
    return repr((tool_of(lookup), sorted(asked.items())))


def only_wanted(lookup: Lookup) -> Lookup:
    """The same without conditions, to find out whether they are the reason."""
    if isinstance(lookup, MenuRequest):
        return MenuRequest(restaurant_id=lookup.restaurant_id, dish=lookup.dish)
    return SearchFilters(**{name: getattr(lookup, name) for name in WANTED})


def anything_else(lookup: Lookup) -> SearchFilters:
    """The same conditions for all food in the user's city."""
    asked = lookup.model_dump(exclude={*WANTED, "restaurant_id", "limit"})
    return SearchFilters(**asked)


def found(result: Result) -> list[tuple[DishInfo, str, float]]:
    """The suitable dishes with the name and rating of their restaurant, best ones first."""
    if isinstance(result, MenuResult):
        place = result.restaurant
        return [(dish, place.name, place.rating) for dish in result.dishes]
    # The best dish of every restaurant first, then the second one of every restaurant.
    return [
        (dish, place.name, place.rating)
        for rank in range(max((len(place.dishes) for place in result.restaurants), default=0))
        for place in result.restaurants
        for dish in place.dishes[rank : rank + 1]
    ]


# Describing a search


def wanted(lookup: Lookup) -> str:
    """What the user wants, without the conditions. Empty if there is only a condition."""
    parts = [f"“{lookup.dish}”"] if lookup.dish else []
    if isinstance(lookup, SearchFilters):
        parts += [f"{lookup.cuisine} cuisine"] if lookup.cuisine else []
        parts += [f"the restaurant “{lookup.restaurant}”"] if lookup.restaurant else []
    return " and ".join(parts)


def conditions(lookup: Lookup) -> dict[str, str]:
    """Every condition in words, in a fixed order."""
    numbers = {
        "max_price": "up to ₹{:,} per dish",
        "min_spice": "spice level {} or more",
        "max_spice": "spice level {} or less",
        "max_eta_minutes": "delivery within {} minutes",
        "min_rating": "restaurant rating {} or more",
    }
    described = {
        name: text.format(value)
        for name, text in numbers.items()
        if (value := getattr(lookup, name, None)) is not None
    }
    if lookup.jain_only:
        described["jain_only"] = "Jain"
    elif lookup.vegetarian_only:
        described["vegetarian_only"] = "vegetarian"
    if lookup.exclude_allergens:
        described["exclude_allergens"] = f"without {', '.join(lookup.exclude_allergens)}"
        if unknown := sorted(set(lookup.exclude_allergens).difference(ALLERGENS)):
            described["exclude_allergens"] += (
                f" (the restaurants give no information about {', '.join(unknown)})"
            )
    return described


def only_order_conditions(lookup: Lookup, order: OrderRestrictions) -> bool:
    """Whether the cart checks every condition of this search again.

    Then the model may know which dishes were excluded: it cannot order one without the user's
    consent. The cart does not check a spice level or a delivery time, for example.
    """
    checked = {
        "exclude_allergens": True,
        "max_price": order.max_total is not None,
        "vegetarian_only": order.vegetarian_only,
        "jain_only": order.jain_only,
    }
    return all(checked.get(name) for name in conditions(lookup))


def another_wish(first: Lookup, second: Lookup, text: str) -> bool:
    """Whether the user's message names both separately, as in "a pizza and a sushi".

    Otherwise the second search is another attempt for the same thing. "Peanut" and "chikki" are
    one wish if the message says "peanut chikki".
    """
    one, two = (words(" ".join(filter(None, (getattr(lookup, name, None) for name in WANTED))))
                for lookup in (first, second))
    parts = [words(part) for part in _BETWEEN_WISHES.split(text)]
    return (
        bool(one and two) and one.isdisjoint(two) and one | two <= words(text)
        and not any(one & part and two & part for part in parts)
    )


# Explaining results


def why_nothing(lookup: Lookup, result: Result, without_conditions: Result | None) -> str:
    """The true reason why no dish was found, from the structured results only.

    The last argument is the result of only_wanted(), or None if that would be the same search.
    """
    if isinstance(result, MenuResult):
        place = result.restaurant.name
        if not result.restaurant.can_order:
            return result.note.replace("This restaurant", place, 1)
        where, conflicting = f"on the menu of {place}", _conflicts(result)
        closed = []
    else:
        where = f"in the open restaurants in {result.applied_profile.city}"
        conflicting = _conflicts(result)
        closed = result.closed_restaurants
    if closed or conflicting:
        names = ", ".join(place.name for place in closed[:3])
        reasons = [f"Only closed restaurants have a suitable dish: {names}."] if closed else []
        if conflicting:
            reasons.append(_conflict_sentence(where, *conflicting))
        return " ".join(reasons)

    demanded = ", ".join(conditions(lookup).values())
    what = wanted(lookup)
    if not what:
        return f"No dish {where} meets all conditions: {demanded}." if demanded else (
            f"There is no dish {where}."
        )
    if without_conditions is not None:
        if found(without_conditions):
            return f"There is a match for {what}, but not with all conditions: {demanded}."
        if conflicting := _conflicts(without_conditions):
            return _conflict_sentence(where, *conflicting)
        if getattr(without_conditions, "closed_restaurants", None):
            return f"Only closed restaurants have a match for {what}."
    return f"There is no match for {what} {where}."


def _conflicts(result: Result) -> tuple[int, list[str]] | None:
    """How many dishes only the profile excludes, and why."""
    if isinstance(result, SearchResult):
        excluded = result.excluded_by_profile
        return (excluded.dishes, list(excluded.reasons)) if excluded.dishes else None
    dishes = result.unsuitable_dishes
    reasons = sorted({reason for dish in dishes for reason in dish.reasons})
    return (len(dishes), reasons) if dishes else None


def _conflict_sentence(where: str, dishes: int, reasons: list[str]) -> str:
    which = "the only matching dish" if dishes == 1 else f"any of the {dishes} matching dishes"
    verb = "it conflicts" if dishes == 1 else "they conflict"
    return (f"I can’t offer you {which} {where}, because {verb} with your profile: "
            f"{', '.join(reasons)}.")


def what_changed(before: Lookup, now: Lookup, result: Result) -> str | None:
    """What was given up between a search without a result and one with a result, in words."""
    food = wanted(now) or "other food"
    if isinstance(now, MenuRequest):
        # A menu can meet these three without a filter.
        place = result.restaurant
        now = SearchFilters(
            **now.model_dump(exclude={"restaurant_id"}),
            restaurant=place.name, cuisine=place.cuisine, min_rating=place.rating,
        )
    given_up = [text for name, text in conditions(before).items() if not _kept(name, before, now)]
    other_food = any(getattr(before, name, None) and not _kept(name, before, now)
                     for name in WANTED)
    if not given_up and not other_food:
        return None
    instead = f" for {food} instead" if other_food else " again"
    without = f", without this condition: {', '.join(given_up)}" if given_up else ""
    return f"So I looked{instead}{without}."


def _kept(name: str, before: Lookup, now: SearchFilters) -> bool:
    old, new = getattr(before, name), getattr(now, name)
    match name:
        case "dish" | "restaurant":
            return words(old) <= words(new or "")
        case "exclude_allergens":
            return set(old) <= set(new)
        case "vegetarian_only":
            return now.vegetarian_only or now.jain_only
        case "jain_only" | "cuisine":
            return new == old
    if new is None:
        return False
    return new <= old if name.startswith("max_") else new >= old


def above_limit(result: Result, limit: int | None) -> str | None:
    """A note if some of the dishes cost more than the whole order may cost."""
    if limit is None or all(dish.price <= limit for dish, _, _ in found(result)):
        return None
    return (f"Some of these cost more than your limit of {rupees(limit)} for this order. The limit "
            "still applies.")
