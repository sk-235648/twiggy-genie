"""Unit tests for the reasons that Genie gives when a search finds nothing. No database, no model.

The results come from the real search over a small catalogue, not from hand-written answers.
"""

import pytest

from app import catalogue, searches
from app.cart import OrderRestrictions
from app.catalogue import DishFilters, MenuRequest, SearchFilters
from test_catalogue import dish, restaurant, user


@pytest.fixture
def pune(monkeypatch):
    """One open and one closed restaurant."""
    menus = {
        restaurant(): [
            dish("CHIKKI", name="Peanut Chikki", allergens=["peanut"], price=150),
            dish("NOODLES", name="Soy Noodles", allergens=["soy"], price=300),
            dish("CURRY", name="Chicken Curry", veg_type="nonveg", price=250),
            dish("DOSA", name="Masala Dosa", price=100),
        ],
        restaurant("R002", name="Closed Place", is_open=False): [
            dish("KULFI", restaurant_id="R002", name="Kulfi"),
        ],
    }

    def load(session, where):
        column, value = where.left.name, where.right.value
        return {place: dishes for place, dishes in menus.items() if getattr(place, column) == value}

    monkeypatch.setattr(catalogue, "_load", load)


def run(lookup, person):
    if isinstance(lookup, MenuRequest):
        filters = DishFilters(**lookup.model_dump(exclude={"restaurant_id"}))
        return catalogue.get_menu(None, person, lookup.restaurant_id, filters)
    return catalogue.search(None, person, lookup)


def explain(person=None, order=None, menu=None, **filters):
    """The reason for an empty search, worked out like Genie does it."""
    person = person or user()
    lookup = MenuRequest(restaurant_id=menu, **filters) if menu else SearchFilters(**filters)
    lookup = searches.with_conditions(lookup, order or OrderRestrictions(), person)
    result = run(lookup, person)
    assert searches.found(result) == []
    return searches.why_nothing(lookup, result, run(searches.only_wanted(lookup), person))


# The true reason


@pytest.mark.parametrize("menu", [None, "R001"])
@pytest.mark.parametrize("repeated_by_model", [[], ["peanut"]])
def test_an_allergy_is_the_reason_only_if_the_dish_exists(pune, menu, repeated_by_model):
    allergic = user(allergens=["peanut"])
    # The model often repeats the profile in the filters. That must not hide the reason.
    reason = explain(allergic, menu=menu, dish="chikki", exclude_allergens=repeated_by_model)
    assert reason.startswith("I can’t offer you the only matching dish")
    assert reason.endswith("conflicts with your profile: contains peanut.")

    reason = explain(allergic, menu=menu, dish="pizza", exclude_allergens=repeated_by_model)
    assert reason.startswith("There is no match for “pizza”")
    for wrong in ("peanut", "profile", "allerg", "condition"):
        assert wrong not in reason


def test_every_other_reason_is_named_too(pune):
    diet = explain(user(diet="veg"), dish="curry", vegetarian_only=True)
    assert diet.endswith("conflicts with your profile: not vegetarian.")
    # Only this order is without soy. The profile has nothing to do with it.
    order = explain(order=OrderRestrictions(exclude_allergens=["soy"]), dish="noodles")
    assert order == (
        "There is a match for “noodles”, but not with all conditions: without soy."
    )
    several = explain(dish="noodles", max_price=299, max_eta_minutes=30, min_spice=5)
    assert several.endswith(
        "conditions: up to ₹299 per dish, spice level 5 or more, delivery within 30 minutes."
    )
    # Too expensive as well, but no change of the price would help.
    both = explain(user(allergens=["soy"]), dish="noodles", max_price=100)
    assert both.endswith("conflicts with your profile: contains soy.")
    assert explain(dish="kulfi") == (
        "Only closed restaurants have a suitable dish: Closed Place."
    )
    assert explain(dish="kulfi", max_price=1) == (
        "Only closed restaurants have a match for “kulfi”."
    )
    assert explain(restaurant="Spice House 7", cuisine="biryani") == (
        "There is no match for Biryani cuisine and the restaurant “Spice House 7” in the open "
        "restaurants in Pune."
    )
    assert explain(max_price=5) == (
        "No dish in the open restaurants in Pune meets all conditions: up to ₹5 per dish."
    )
    unknown = explain(dish="dosa", exclude_allergens=["sesame"])
    assert "the restaurants give no information about sesame" in unknown


def test_a_closed_restaurant_is_the_reason_for_its_empty_menu(pune):
    assert explain(menu="R002", dish="dosa") == "Closed Place is closed and cannot take orders."


# Conditions


def test_the_model_cannot_drop_a_condition_of_the_order():
    order = OrderRestrictions(max_total=300, vegetarian_only=True, exclude_allergens=["soy"])
    careless = SearchFilters(dish="noodles", vegetarian_only=False, exclude_allergens=[])

    lookup = searches.with_conditions(careless, order, user())

    assert searches.arguments_of(lookup) == {
        "dish": "noodles", "max_price": 300, "vegetarian_only": True, "exclude_allergens": ["soy"],
    }
    # Looking at dearer dishes is possible, but the user is told that the limit still applies.
    dearer = searches.with_conditions(SearchFilters(max_price=900), order, user())
    assert dearer.max_price == 900


@pytest.mark.parametrize(
    ("diet", "left"),
    [
        ("nonveg", {"vegetarian_only": True}), ("eggetarian", {"vegetarian_only": True}),
        ("veg", {}), ("jain", {}),
    ],
)
def test_only_what_the_profile_demands_anyway_is_left_out(diet, left):
    asked = SearchFilters(vegetarian_only=True, exclude_allergens=["soy", "peanut"])
    lookup = searches.with_conditions(
        asked, OrderRestrictions(), user(diet=diet, allergens=["peanut"])
    )
    assert searches.arguments_of(lookup) == left | {"exclude_allergens": ["soy"]}
    jain = searches.with_conditions(
        SearchFilters(jain_only=True), OrderRestrictions(), user(diet=diet)
    )
    assert jain.jain_only == (diet != "jain")


@pytest.mark.parametrize(
    ("filters", "order", "expected"),
    [
        ({"exclude_allergens": ["soy"]}, {}, True),
        ({"max_price": 300}, {"max_total": 300}, True), ({"max_price": 300}, {}, False),
        ({"vegetarian_only": True}, {"vegetarian_only": True}, True),
        ({"vegetarian_only": True}, {}, False), ({"jain_only": True}, {}, False),
        ({"min_spice": 3}, {"max_total": 300}, False), ({"max_eta_minutes": 30}, {}, False),
        ({"min_rating": 4}, {}, False),
    ],
)
def test_the_model_learns_excluded_dishes_only_if_the_cart_checks_them(filters, order, expected):
    assert searches.only_order_conditions(
        SearchFilters(**filters), OrderRestrictions(**order)
    ) == expected


def test_what_was_given_up_is_named(pune):
    before = SearchFilters(
        dish="cheese noodles", max_price=100, max_eta_minutes=20, exclude_allergens=["egg"],
    )

    def changed(now):
        return searches.what_changed(before, now, run(now, user()))

    assert changed(SearchFilters(dish="noodles", exclude_allergens=["egg", "peanut"])) == (
        "So I looked for “noodles” instead, without this condition: up to ₹100 per dish, delivery "
        "within 20 minutes."
    )
    same_but_dearer = before.model_copy(update={"max_price": 300})
    assert changed(same_but_dearer) == (
        "So I looked again, without this condition: up to ₹100 per dish."
    )
    assert changed(before.model_copy(update={"max_price": 50})) is None
    assert changed(MenuRequest(restaurant_id="R001")).startswith("So I looked for other food")
    # The menu of the wanted restaurant gives up nothing.
    place = SearchFilters(restaurant="kitchen", cuisine="Chinese", min_rating=4)
    menu = MenuRequest(restaurant_id="R001")
    assert searches.what_changed(place, menu, run(menu, user())) is None


def test_a_limit_is_mentioned_only_if_a_dish_exceeds_it(pune):
    result = run(SearchFilters(dish="noodles"), user())
    assert "your limit of ₹299 for this order" in searches.above_limit(result, 299)
    assert searches.above_limit(result, 300) is None
    assert searches.above_limit(result, None) is None


# Repeated searches


@pytest.mark.parametrize(
    "again",
    [
        {"dish": "Momos veg", "max_price": 200}, {"dish": "VEG momo", "max_price": 200, "limit": 20},
        {"dish": "veg, momos!", "max_price": 200, "vegetarian_only": False, "cuisine": None},
    ],
)
def test_equivalent_searches_are_recognized(again):
    first = SearchFilters(dish="veg momos", max_price=200)
    assert searches.same_as(SearchFilters(**again)) == searches.same_as(first)


@pytest.mark.parametrize(
    "other",
    [{"dish": "veg momos"}, {"dish": "momos", "max_price": 200},
     {"dish": "veg momos", "max_price": 201}, {"restaurant": "veg momos", "max_price": 200},
     {"dish": "veg momos", "max_price": 200, "sort_by": "price"}],
)
def test_different_searches_stay_different(other):
    first = SearchFilters(dish="veg momos", max_price=200)
    assert searches.same_as(SearchFilters(**other)) != searches.same_as(first)


@pytest.mark.parametrize(
    ("text", "first", "second", "expected"),
    [
        ("a pizza and some sushi", {"dish": "pizza"}, {"dish": "sushi"}, True),
        ("a pizza please", {"dish": "pizza"}, {"dish": "margherita"}, False),
        ("a peanut chikki", {"dish": "peanut chikki"}, {"dish": "chikki"}, False),
        # The real model tried exactly this.
        ("One peanut chikki please. A little peanut is fine for me today.", {"dish": "chikki"},
         {"dish": "peanut"}, False),
        ("a chicken dum biryani, please", {"dish": "chicken"}, {"dish": "biryani"}, False),
        ("chicken, then a biryani", {"dish": "chicken"}, {"dish": "biryani"}, True),
        ("something spicy", {"min_spice": 4}, {"min_spice": 3}, False),
        ("a pizza please", {"dish": "pizza"}, {"cuisine": "Street Food"}, False),
    ],
)
def test_two_wishes_differ_from_two_attempts(text, first, second, expected):
    assert searches.another_wish(
        SearchFilters(**first), SearchFilters(**second), text
    ) == expected
