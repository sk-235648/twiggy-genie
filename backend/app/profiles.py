"""What clients may send and receive about users, and how profile values are normalized."""

import re
from datetime import datetime
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
)

from app.models import Allergen, Diet

# Only spellings with one clear meaning. Others, such as "vegan", are refused, because
# accepting a diet that cannot be enforced would be a false promise.
DIET_ALIASES: dict[str, Diet] = {
    "vegetarian": "veg",
    "pure_veg": "veg",
    "eggitarian": "eggetarian",
    "non_veg": "nonveg",
    "non_vegetarian": "nonveg",
    "nonvegetarian": "nonveg",
}

# An alias may restrict more than was asked, never less: "nuts" means both kinds.
ALLERGEN_ALIASES: dict[str, tuple[Allergen, ...]] = {
    "nut": ("peanut", "tree_nut"),
    "nuts": ("peanut", "tree_nut"),
    "peanuts": ("peanut",),
    "groundnut": ("peanut",),
    "groundnuts": ("peanut",),
    "tree_nuts": ("tree_nut",),
    "treenut": ("tree_nut",),
    "treenuts": ("tree_nut",),
    "milk": ("dairy",),
    "lactose": ("dairy",),
    "eggs": ("egg",),
    "wheat": ("gluten",),
    "soya": ("soy",),
    "soybean": ("soy",),
    "soybeans": ("soy",),
    "prawn": ("shellfish",),
    "prawns": ("shellfish",),
    "shrimp": ("shellfish",),
}

# The catalogue's spelling of its cities.
CITIES = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "chennai": "Chennai",
    "madras": "Chennai",
    "delhi": "Delhi",
    "new_delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "pune": "Pune",
    "poona": "Pune",
}


def _key(value: str) -> str:
    """Make spellings such as "Tree Nut", "tree-nut" and "TREE_NUT" equal."""
    return re.sub(r"[\s_-]+", "_", value.casefold()).strip("_")


def _diet(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    key = _key(value)
    return DIET_ALIASES.get(key, key)


def _allergens(values: list[str]) -> list[str]:
    """Map known spellings and keep everything else.

    An unknown allergen must stay visible: it is any value that is not in ALLERGENS. The
    catalogue says nothing about it, so no dish can be called safe for that user.
    """
    found: set[str] = set()
    for value in values:
        key = _key(value)
        if not re.search(r"[^\W\d_]", key):
            raise ValueError("each allergen must be a word")
        found.update(ALLERGEN_ALIASES.get(key, (key,)))
    return sorted(found)


def _not_a_boolean(value: Any) -> Any:
    if isinstance(value, bool):  # Python would treat true as the number 1
        raise ValueError("must be a number")
    return value


# PostgreSQL cannot store the NUL character.
NO_NUL = r"^[^\x00]*$"
NOT_BOOLEAN = BeforeValidator(_not_a_boolean)

DietField = Annotated[Diet, BeforeValidator(_diet)]
CityField = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=NO_NUL),
    # An unknown city is kept. Searching there finds no restaurants.
    AfterValidator(lambda city: CITIES.get(_key(city), city)),
]
AddressField = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=NO_NUL)
]
AllergensField = Annotated[
    list[Annotated[str, StringConstraints(max_length=100, pattern=NO_NUL)]],
    Field(max_length=50),
    AfterValidator(_allergens),
]
# Whole rupees. The upper limit is the largest number the column can hold.
BudgetField = Annotated[int, Field(ge=0, le=2_147_483_647), NOT_BOOLEAN]
EmailField = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=254,
        pattern=r"^[^@\s\x00-\x1f\x7f]+@[^@\s\x00-\x1f\x7f]+\.[^@\s\x00-\x1f\x7f]+$",
    ),
]


# Requests


class WebRequest(BaseModel):
    # Fields such as user_id are refused, not ignored.
    model_config = ConfigDict(extra="forbid")


class SignupRequest(WebRequest):
    email: EmailField
    password: SecretStr = Field(min_length=8, max_length=128)
    diet: DietField
    city: CityField
    allergens: AllergensField = []
    address: AddressField | None = None
    budget: BudgetField | None = None


class LoginRequest(WebRequest):
    email: EmailField
    password: SecretStr = Field(max_length=128)


class ProfileUpdate(WebRequest):
    """Only the fields that were sent are changed.

    The None defaults mean "not sent". Sending null is allowed only for address and budget.
    """

    diet: DietField = None
    city: CityField = None
    allergens: AllergensField = None
    address: AddressField | None = None
    budget: BudgetField | None = None


class EvaluationRequest(BaseModel):
    # Set by the assessment. Extra fields are ignored so that they cannot fail a request.
    model_config = ConfigDict(extra="ignore")

    diet: DietField
    city: CityField
    allergens: AllergensField = []
    budget: BudgetField | None = None


# Responses


class Profile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    email: str
    city: str
    address: str | None
    diet: Diet
    allergens: list[str]
    budget: int | None


class McpToken(BaseModel):
    token: str
    expires_at: datetime


class EvaluationToken(BaseModel):
    token: str
