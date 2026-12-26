"""Which dishes a person may have. Everything that shows or orders dishes uses these rules.

They run in code, so they also hold when an AI model is wrong or has been manipulated.
"""

from collections.abc import Iterable

from app.models import ALLERGENS, Diet, Dish

# The veg_type values that fit each diet. "jain" also needs jain_friendly.
ALLOWED_TYPES: dict[Diet, set[str]] = {
    "veg": {"veg"},
    "jain": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
}


def requested_diet(vegetarian_only: bool, jain_only: bool) -> Diet:
    """The diet that a request asks for, on top of the profile. "nonveg" adds nothing."""
    return "jain" if jain_only else "veg" if vegetarian_only else "nonveg"


def known_allergens(dish: Dish) -> list[str]:
    """The dish's recorded allergens. An egg dish contains egg even if its list omits it."""
    return sorted({*dish.allergens, *(["egg"] if dish.veg_type == "egg" else [])})


def conflicts(dish: Dish, diet: Diet, allergens: Iterable[str]) -> list[str]:
    """Return every reason why this dish is unsuitable. An empty list means it is allowed.

    The catalogue only knows the values in ALLERGENS. Any other allergen conflicts with
    every dish, because nothing shows that a dish is free of it.
    """
    reasons = []
    if dish.veg_type not in ALLOWED_TYPES[diet]:
        reasons.append("not eggetarian" if diet == "eggetarian" else "not vegetarian")
    elif diet == "jain" and not dish.jain_friendly:
        reasons.append("not Jain-friendly")
    for allergen in sorted(set(allergens)):
        if allergen not in ALLERGENS:
            reasons.append(f"no information about {allergen}")
        elif allergen in known_allergens(dish):
            reasons.append(f"contains {allergen}")
    return reasons
