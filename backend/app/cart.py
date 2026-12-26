"""The cart: what a user is about to order, and the rules that every cart must follow.

REST and MCP both call these functions. Prices, availability and the user's profile are
always read from the database, never taken from a request.
"""

from dataclasses import dataclass, replace
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import models
from app.catalogue import CITY_CENTRES, WITHOUT_DESCRIPTION, RestaurantId, travel_minutes
from app.eligibility import conflicts, known_allergens, requested_diet
from app.models import MAX_QUANTITY, Allergen, CartItem, Dish, Restaurant, User
from app.profiles import NOT_BOOLEAN, AllergensField, BudgetField, WebRequest

ErrorCode = Literal[
    "dish_not_found", "item_not_in_cart", "order_not_found",
    "dish_not_allowed", "restaurant_closed", "other_city", "different_restaurant",
    "quantity_limit", "over_limit", "limit_locked", "cart_empty", "address_missing",
    "confirmation_invalid", "confirmation_expired", "confirmation_outdated",
    "cancellation_closed",
]


class CommerceError(Exception):
    """A request that the rules refuse. It ends the transaction, so nothing is changed."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


# Requests

DishId = RestaurantId  # both are letters and digits
Quantity = Annotated[int, Field(ge=0, le=MAX_QUANTITY), NOT_BOOLEAN]


class OrderRestrictions(BaseModel):
    """What the user stated for this order only. It is stored with the cart until the order.

    Restrictions add to the profile and to each other. Giving one can only make the order
    stricter, so leaving one out in a later call never drops it.
    """

    model_config = ConfigDict(extra="forbid")

    max_total: BudgetField | None = Field(
        default=None,
        description="Most that the whole order may cost in rupees, inclusive. Use 300 for "
        "'within 300' and 299 for 'under 300'. It stays in force and is always enforced. "
        "This cannot raise a limit that is already set.",
    )
    vegetarian_only: bool = Field(
        default=False, description="The user wants only vegetarian dishes in this order."
    )
    jain_only: bool = Field(
        default=False, description="The user wants only Jain-friendly dishes in this order."
    )
    exclude_allergens: AllergensField = Field(
        default=[],
        description="Allergens to keep out of this order, in addition to those in the profile.",
    )


class DishChange(BaseModel):
    dish_id: DishId = Field(description="An ID from search_restaurants or get_menu, like D0001.")
    quantity: Quantity | None = Field(
        default=None,
        description="Portions, 1 if left out. With replace_dish_id, the old quantity if left "
        "out. 0 removes the dish and needs mode 'set'.",
    )
    mode: Literal["add", "set"] = Field(
        default="add",
        description="'add' puts more portions in the cart. 'set' makes quantity the new total "
        "of this dish, for example for 'make it two'.",
    )
    replace_dish_id: DishId | None = Field(
        default=None,
        description="A dish in the cart to swap for dish_id. If the swap is refused, the "
        "cart stays as it is.",
    )
    start_new_cart: bool = Field(
        default=False,
        description="Remove everything else from the cart first. A cart holds dishes of one "
        "restaurant, so use this to change it, but only after the user has agreed.",
    )


# Pydantic lists the fields of the last class first.
class CartChange(OrderRestrictions, DishChange):
    """One change to one dish, optionally with restrictions for the whole order."""

    lift_restrictions: list[
        Literal["max_total", "vegetarian_only", "jain_only", "exclude_allergens"]
    ] = Field(
        default=[],
        description="Restrictions of this order to give up. Only for restrictions that the "
        "user has explicitly withdrawn, never to make a dish fit. To raise the limit, lift "
        "max_total and give the new max_total. The profile cannot be lifted.",
    )

    @model_validator(mode="after")
    def _no_contradictions(self) -> Self:
        if self.mode == "set" and self.quantity is None:
            raise ValueError("mode 'set' needs a quantity")
        if self.quantity == 0 and (
            self.mode == "add" or self.replace_dish_id or self.start_new_cart
        ):
            raise ValueError(
                "quantity 0 removes dish_id. Use it with mode 'set', without replace_dish_id "
                "and start_new_cart"
            )
        if self.replace_dish_id and self.start_new_cart:
            raise ValueError("use either replace_dish_id or start_new_cart, not both")
        if self.replace_dish_id == self.dish_id:
            raise ValueError("replace_dish_id and dish_id are the same dish")
        for name in ("vegetarian_only", "jain_only"):
            if name in self.lift_restrictions and getattr(self, name):
                raise ValueError(f"{name} cannot be lifted and requested at the same time")
        return self


class QuantityUpdate(WebRequest):
    quantity: Quantity = Field(description="The new total of this dish. 0 removes it.")


class RestrictionsUpdate(WebRequest):
    """What users set themselves on the website. Only the fields that were sent are changed.

    Unlike every other change, this can also loosen a restriction. The None defaults mean
    "not sent". Sending null is allowed only for max_total and removes the limit.
    """

    max_total: BudgetField | None = None
    vegetarian_only: bool = None
    jain_only: bool = None
    exclude_allergens: AllergensField = None


# Responses


class CommerceProblem(BaseModel):
    """The body of a refused request: 404 for something unknown, otherwise 409."""

    detail: str
    code: ErrorCode


class RestaurantInfo(BaseModel):
    restaurant_id: str
    name: str


class CartItemInfo(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int = Field(description="Whole rupees.")
    line_total: int
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(description="0 (none) to 5 (very hot).")
    allergens: list[Allergen]


class RestrictionsInfo(BaseModel):
    """What the user stated for this order only, in addition to the profile."""

    max_total: int | None = Field(description="Limit for the whole order. null means none.")
    vegetarian_only: bool
    jain_only: bool
    exclude_allergens: list[str]


class Problem(BaseModel):
    code: ErrorCode
    message: str
    dish_id: str | None = Field(default=None, description="The dish to remove or replace.")


class CartInfo(BaseModel):
    version: int = Field(description="Goes up with every change. A lower one is older.")
    restaurant: RestaurantInfo | None = Field(description="null if the cart is empty.")
    items: list[CartItemInfo]
    total: int = Field(description="Whole rupees. There are no other charges.")
    restrictions: RestrictionsInfo
    usual_budget: int | None = Field(
        description="What the user usually spends per order. Going above it is possible, "
        "but only with the user's explicit permission."
    )
    over_usual_budget: bool
    eta_minutes: int | None = Field(
        description="Estimated minutes until delivery. null if nothing can be delivered."
    )
    can_checkout: bool = Field(description="Whether preview_order will work now.")
    problems: list[Problem] = Field(description="What must be solved before ordering.")


# Loading


# The quantity of each dish, and the restrictions.
Contents = tuple[dict[str, int], RestrictionsInfo]


@dataclass(frozen=True)
class Line:
    dish: Dish
    restaurant: Restaurant
    quantity: int


@dataclass
class LoadedCart:
    row: models.Cart
    lines: list[Line]

    @property
    def total(self) -> int:
        return sum(line.dish.price * line.quantity for line in self.lines)

    @property
    def restrictions(self) -> RestrictionsInfo:
        return RestrictionsInfo.model_validate(self.row, from_attributes=True)

    @property
    def contents(self) -> Contents:
        return {line.dish.id: line.quantity for line in self.lines}, self.restrictions


def lock_user(session: Session, user: User) -> None:
    """Make this user's changes run one after another, and read the profile again.

    Everything that changes a cart or an order locks this one row first. Changing the
    profile locks it too, so a profile cannot change in the middle of an order. Users
    never wait for each other, and with a single lock there can be no deadlock.
    """
    session.scalars(
        select(User)
        .where(User.id == user.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one()


def load(session: Session, user: User) -> LoadedCart:
    """Read the cart with current prices. One query, so that all parts fit together."""
    rows = session.execute(
        select(models.Cart, CartItem.quantity, Dish, Restaurant)
        .outerjoin(CartItem, CartItem.user_id == models.Cart.user_id)
        .outerjoin(Dish, Dish.id == CartItem.dish_id)
        .outerjoin(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(models.Cart.user_id == user.id)
        .order_by(CartItem.added_at, CartItem.dish_id)
        .options(WITHOUT_DESCRIPTION)
        .execution_options(populate_existing=True)
    ).all()
    if not rows:
        row = models.Cart(user_id=user.id, version=0)
        _reset_restrictions(row)
        return LoadedCart(row, [])
    return LoadedCart(
        rows[0][0],
        [Line(dish, restaurant, quantity) for _, quantity, dish, restaurant in rows if dish],
    )


def _find_dish(session: Session, dish_id: str) -> Line:
    row = session.execute(
        select(Dish, Restaurant)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Dish.id == dish_id)
        .options(WITHOUT_DESCRIPTION)
    ).first()
    if row is None:
        raise CommerceError("dish_not_found", f"There is no dish with the ID {dish_id}.")
    return Line(*row, quantity=0)


# Rules


def rupees(amount: int) -> str:
    return f"₹{amount:,}"


def find_problems(user: User, cart: LoadedCart) -> list[Problem]:
    """Check the whole cart against the current profile, restrictions and catalogue."""
    problems = []
    diet = requested_diet(cart.row.vegetarian_only, cart.row.jain_only)
    for line in cart.lines:
        # The profile is always checked on its own, so an order can only be stricter.
        reasons = [
            *conflicts(line.dish, user.diet, user.allergens),
            *conflicts(line.dish, diet, cart.row.exclude_allergens),
        ]
        if reasons:
            message = f"{line.dish.name} ({line.dish.id}): {', '.join(dict.fromkeys(reasons))}."
            problems.append(
                Problem(code="dish_not_allowed", message=message, dish_id=line.dish.id)
            )
    restaurants = list({line.restaurant.id: line.restaurant for line in cart.lines}.values())
    for restaurant in restaurants:
        if not restaurant.is_open:
            message = f"{restaurant.name} is closed and cannot take orders."
            problems.append(Problem(code="restaurant_closed", message=message))
        if restaurant.city != user.city:
            message = f"{restaurant.name} is in {restaurant.city} and does not deliver to "
            problems.append(Problem(code="other_city", message=f"{message}{user.city}."))
    if len(restaurants) > 1:
        message = (
            f"The cart has dishes from {restaurants[0].name}, and this one is from "
            f"{restaurants[1].name}. An order can have only one restaurant. If the user agrees "
            "to give up the current cart, repeat this with start_new_cart."
        )
        problems.append(Problem(code="different_restaurant", message=message))
    elif cart.row.max_total is not None and cart.total > cart.row.max_total:
        message = (
            f"The total of {rupees(cart.total)} is above the limit of "
            f"{rupees(cart.row.max_total)} for this order."
        )
        problems.append(Problem(code="over_limit", message=message))
    return problems


def find_checkout_problems(user: User, cart: LoadedCart) -> list[Problem]:
    """Everything that prevents ordering this cart now."""
    if not cart.lines:
        return [Problem(code="cart_empty", message="The cart is empty.")]
    problems = find_problems(user, cart)
    # Evaluation users have no email and, by the assessment's contract, only a city.
    if user.email is not None and user.address is None:
        message = "Save a delivery address in the Twiggy Genie profile before ordering."
        problems.append(Problem(code="address_missing", message=message))
    return problems


def refuse(problems: list[Problem]) -> None:
    """Raise all problems as one error, with the code of the first."""
    if problems:
        raise CommerceError(problems[0].code, " ".join(problem.message for problem in problems))


def add_restrictions(row: models.Cart, wanted: OrderRestrictions) -> None:
    """Make the order stricter. This never loosens anything that is already stored."""
    if wanted.max_total is not None:
        if row.max_total is not None and wanted.max_total > row.max_total:
            raise CommerceError(
                "limit_locked",
                f"The user limited this order to {rupees(row.max_total)}, so it cannot be raised "
                f"to {rupees(wanted.max_total)} here. Only if the user has explicitly asked for "
                "a higher limit, use lift_restrictions: ['max_total'] in add_to_cart together "
                "with the new max_total.",
            )
        row.max_total = wanted.max_total
    row.vegetarian_only |= wanted.vegetarian_only
    row.jain_only |= wanted.jain_only
    row.exclude_allergens = sorted({*row.exclude_allergens, *wanted.exclude_allergens})


def _reset_restrictions(row: models.Cart) -> None:
    row.max_total, row.vegetarian_only, row.jain_only = None, False, False
    row.exclude_allergens = []


# Changes


def save(session: Session, cart: LoadedCart, before: Contents) -> None:
    """Store what differs from before. Every real change gives the cart a new version."""
    if cart.contents == before:
        return
    old, new = before[0], cart.contents[0]
    cart.row.version += 1
    session.add(cart.row)
    session.flush()
    if removed := old.keys() - new.keys():
        session.execute(
            delete(CartItem).where(
                CartItem.user_id == cart.row.user_id, CartItem.dish_id.in_(removed)
            )
        )
    for dish_id, quantity in new.items():
        if old.get(dish_id) != quantity:
            session.execute(
                insert(CartItem)
                .values(user_id=cart.row.user_id, dish_id=dish_id, quantity=quantity)
                .on_conflict_do_update(
                    index_elements=["user_id", "dish_id"], set_={"quantity": quantity}
                )
            )


def empty(session: Session, cart: LoadedCart) -> None:
    """Remove all items and restrictions, because the order was placed or given up."""
    before = cart.contents
    cart.lines = []
    _reset_restrictions(cart.row)
    save(session, cart, before)


def view(session: Session, user: User) -> CartInfo:
    return describe(user, load(session, user))


def change_item(session: Session, user: User, change: CartChange) -> CartInfo:
    """Add, set, remove or replace one dish. Either the whole change is saved or nothing."""
    lock_user(session, user)
    cart = load(session, user)
    before = cart.contents

    lines = {} if change.start_new_cart else {line.dish.id: line for line in cart.lines}
    quantity = change.quantity
    if change.replace_dish_id is not None:
        replaced = lines.pop(change.replace_dish_id, None)
        if replaced is None:
            raise _not_in_cart(change.replace_dish_id)
        quantity = quantity or replaced.quantity
    line = lines.get(change.dish_id)
    if change.mode == "add":
        quantity = (quantity or 1) + (line.quantity if line else 0)
    if quantity > MAX_QUANTITY:
        raise CommerceError(
            "quantity_limit",
            f"A cart can have at most {MAX_QUANTITY} portions of one dish, not {quantity}.",
        )
    if quantity == 0:
        if line is None:
            raise _not_in_cart(change.dish_id)
        del lines[change.dish_id]
    else:
        line = line or _find_dish(session, change.dish_id)
        lines[change.dish_id] = replace(line, quantity=quantity)
    cart.lines = list(lines.values())

    for name in change.lift_restrictions:
        setattr(cart.row, name, {"max_total": None, "exclude_allergens": []}.get(name, False))
    add_restrictions(cart.row, change)

    # Reducing and removing always work, also when the cart has become invalid. Anything
    # that adds food must leave a cart that can be ordered.
    if quantity > before[0].get(change.dish_id, 0):
        refuse(find_problems(user, cart))
    save(session, cart, before)
    return describe(user, cart)


def set_quantity(session: Session, user: User, dish_id: str, quantity: int) -> CartInfo:
    change = CartChange(dish_id=dish_id, quantity=quantity, mode="set")
    return change_item(session, user, change)


def set_restrictions(session: Session, user: User, values: dict[str, Any]) -> CartInfo:
    """Store what the user entered on the website. This is the only way to loosen directly."""
    lock_user(session, user)
    cart = load(session, user)
    before = cart.contents
    for name, value in values.items():
        setattr(cart.row, name, value)
    save(session, cart, before)
    return describe(user, cart)


def clear(session: Session, user: User) -> CartInfo:
    lock_user(session, user)
    cart = load(session, user)
    empty(session, cart)
    return describe(user, cart)


def _not_in_cart(dish_id: str) -> CommerceError:
    return CommerceError("item_not_in_cart", f"{dish_id} is not in the cart.")


# Descriptions for clients


def eta_minutes(user: User, cart: LoadedCart) -> int | None:
    """Travel plus the slowest dish, because the restaurant prepares all dishes together."""
    if not cart.lines:
        return None
    restaurant = cart.lines[0].restaurant
    if not restaurant.is_open or restaurant.city != user.city:
        return None
    travel = travel_minutes(restaurant, CITY_CENTRES[restaurant.city])
    return travel + max(line.dish.prep_minutes for line in cart.lines)


def describe_restaurant(cart: LoadedCart) -> RestaurantInfo:
    restaurant = cart.lines[0].restaurant
    return RestaurantInfo(restaurant_id=restaurant.id, name=restaurant.name)


def describe_items(cart: LoadedCart) -> list[CartItemInfo]:
    return [
        CartItemInfo(
            dish_id=line.dish.id,
            name=line.dish.name,
            quantity=line.quantity,
            unit_price=line.dish.price,
            line_total=line.dish.price * line.quantity,
            veg_type=line.dish.veg_type,
            jain_friendly=line.dish.jain_friendly,
            spice_level=line.dish.spice_level,
            allergens=known_allergens(line.dish),
        )
        for line in cart.lines
    ]


def over_usual_budget(user: User, cart: LoadedCart) -> bool:
    return user.budget is not None and cart.total > user.budget


def describe(user: User, cart: LoadedCart) -> CartInfo:
    problems = find_checkout_problems(user, cart)
    return CartInfo(
        version=cart.row.version,
        restaurant=describe_restaurant(cart) if cart.lines else None,
        items=describe_items(cart),
        total=cart.total,
        restrictions=cart.restrictions,
        usual_budget=user.budget,
        over_usual_budget=over_usual_budget(user, cart),
        eta_minutes=eta_minutes(user, cart),
        can_checkout=not problems,
        problems=problems,
    )
