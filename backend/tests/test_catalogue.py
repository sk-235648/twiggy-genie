"""Unit tests for eligibility, search, menus and delivery estimates. They need no database."""

import itertools
import json
import random

import pytest
from pydantic import ValidationError

from app import catalogue
from app.catalogue import DishFilters, MenuResult, SearchFilters, SearchResult
from app.eligibility import conflicts, known_allergens
from app.models import ALLERGENS, Dish, Restaurant, User
from app.profiles import CITIES

LAT, LNG = catalogue.CITY_CENTRES["Pune"]
KM_PER_DEGREE = 111.195  # north to south


def restaurant(id_="R001", **changes):
    values = {
        "id": id_, "name": f"Test Kitchen {int(id_[1:])}", "city": "Pune", "cuisine": "Chinese",
        "lat": LAT, "lng": LNG, "rating": 4.0, "open_hours": "10:00-22:00", "is_open": True,
        "price_band": 2,
    }
    return Restaurant(**values | changes)


def dish(id_="D0001", **changes):
    values = {
        "id": id_, "restaurant_id": "R001", "name": "Veg Momos (Large)", "veg_type": "veg",
        "jain_friendly": False, "spice_level": 3, "allergens": [], "price": 200,
        "prep_minutes": 10, "rating": 4.0,
    }
    return Dish(**values | changes)


def user(**changes):
    return User(**{"city": "Pune", "diet": "nonveg", "allergens": [], "budget": None} | changes)


@pytest.fixture
def use(monkeypatch):
    """Use this catalogue instead of the database: use((restaurant, [dish, ...]), ...)."""

    def use_menus(*menus):
        monkeypatch.setattr(catalogue, "_load", lambda session, where: dict(menus))

    return use_menus


def search(person=None, **filters) -> SearchResult:
    return catalogue.search(None, person or user(), SearchFilters(**filters))


def menu(person=None, **filters) -> MenuResult:
    return catalogue.get_menu(None, person or user(), "R001", DishFilters(**filters))


def found(result):
    """The restaurants and dishes of a search, in order."""
    return {
        match.restaurant_id: [dish.dish_id for dish in match.dishes]
        for match in result.restaurants
    }


# Eligibility


@pytest.mark.parametrize(
    ("diet", "allowed"),
    [
        ("veg", {"veg", "jain"}),
        ("jain", {"jain"}),
        ("eggetarian", {"veg", "jain", "egg"}),
        ("nonveg", {"veg", "jain", "egg", "nonveg"}),
    ],
)
def test_each_diet_allows_exactly_its_dishes(diet, allowed):
    dishes = {
        "veg": dish(),
        "jain": dish(jain_friendly=True),
        "egg": dish(veg_type="egg", allergens=["egg"]),
        "nonveg": dish(veg_type="nonveg"),
    }
    assert {kind for kind, item in dishes.items() if not conflicts(item, diet, [])} == allowed


def test_every_reason_is_reported():
    item = dish(veg_type="nonveg", allergens=["dairy", "shellfish", "soy"])
    assert conflicts(item, "veg", ["soy", "shellfish", "egg"]) == [
        "not vegetarian", "contains shellfish", "contains soy",
    ]
    assert conflicts(item, "eggetarian", []) == ["not eggetarian"]
    assert conflicts(dish(), "jain", []) == ["not Jain-friendly"]


@pytest.mark.parametrize("allergen", ALLERGENS)
def test_allergens_count_for_every_diet(allergen):
    item = dish(jain_friendly=True, allergens=[allergen])
    for diet in ("veg", "jain", "eggetarian", "nonveg"):
        assert conflicts(item, diet, [allergen]) == [f"contains {allergen}"]
        assert conflicts(item, diet, set(ALLERGENS) - {allergen}) == []


def test_an_egg_dish_contains_egg_even_if_its_allergens_omit_it(use):
    inconsistent = dish(veg_type="egg", allergens=["soy"])
    assert known_allergens(inconsistent) == ["egg", "soy"]
    assert conflicts(inconsistent, "eggetarian", ["egg"]) == ["contains egg"]
    assert conflicts(inconsistent, "nonveg", ["egg"]) == ["contains egg"]
    assert conflicts(inconsistent, "eggetarian", []) == []

    use((restaurant(), [inconsistent]))
    assert search(user(allergens=["egg"])).restaurants == []
    assert search(exclude_allergens=["egg"]).restaurants == []
    assert menu().dishes[0].allergens == ["egg", "soy"]


def test_an_unknown_allergen_conflicts_with_every_dish():
    # "nuts" is an alias that profiles translate. Untranslated, it must not pass as harmless.
    for unknown in ("sesame", "nuts"):
        assert conflicts(dish(), "nonveg", [unknown]) == [f"no information about {unknown}"]


def test_ingredients_are_not_guessed_from_names():
    assert conflicts(dish(name="Peanut Egg Prawn Special"), "veg", ["peanut", "egg"]) == []


# Filters


@pytest.mark.parametrize(
    ("name", "accepted", "refused"),
    [
        ("max_price", 200, 199),
        ("max_price", 1000, 0),
        ("min_spice", 3, 4),
        ("max_spice", 3, 2),
        ("max_eta_minutes", 10, 9),
        ("min_rating", 4.0, 4.1),
        ("dish", "momo", "noodles"),
        ("dish", "LARGE veg momos", "small veg momos"),
        ("dish", "chinese momos", "indian momos"),
        ("dish", "veg", "ve"),
        ("restaurant", "kitchen test", "kitchen best"),
        ("cuisine", " chinese ", "South  indian"),
    ],
)
def test_each_filter_at_its_boundary(use, name, accepted, refused):
    use((restaurant(), [dish()]))
    assert found(search(**{name: accepted})) == {"R001": ["D0001"]}
    result = search(**{name: refused})
    assert result.restaurants == []
    assert result.note == "No dish meets all conditions. No condition was relaxed."


def test_spice_zero_is_a_real_limit(use):
    use((restaurant(), [dish("D0001", spice_level=0), dish("D0002", spice_level=1)]))
    assert found(search(max_spice=0)) == {"R001": ["D0001"]}
    assert found(search(min_spice=0, max_spice=0)) == {"R001": ["D0001"]}


def test_one_dish_must_meet_all_conditions(use):
    cheap = dish("D0001", price=100, spice_level=0, prep_minutes=40, veg_type="nonveg")
    spicy = dish("D0002", price=900, spice_level=5, prep_minutes=40, veg_type="nonveg")
    fast = dish("D0003", price=900, spice_level=0, prep_minutes=5, veg_type="nonveg")
    vegetarian = dish("D0004", price=900, spice_level=0, prep_minutes=40)
    use((restaurant(), [cheap, spicy, fast, vegetarian]))
    conditions = {
        "D0001": {"max_price": 100},
        "D0002": {"min_spice": 5},
        "D0003": {"max_eta_minutes": 5},
        "D0004": {"vegetarian_only": True},
    }
    for id_, condition in conditions.items():
        assert found(search(**condition)) == {"R001": [id_]}
        assert [item.dish_id for item in menu(**condition).dishes] == [id_]
    # The restaurant has a dish for each condition, but none that meets two of them.
    for first, second in itertools.combinations(conditions.values(), 2):
        assert search(**first, **second).restaurants == []
        assert menu(**first, **second).dishes == []


EVERY_KIND = [
    dish(f"D{number:04d}", veg_type=veg_type, jain_friendly=jain, allergens=allergens)
    for number, ((veg_type, jain), allergens) in enumerate(
        itertools.product(
            [("veg", True), ("veg", False), ("egg", False), ("nonveg", False)],
            [[], ["peanut"], ["dairy", "egg"], ["peanut", "soy"]],
        )
    )
]


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
@pytest.mark.parametrize("allergens", [[], ["peanut"], ["egg", "soy"]])
def test_filters_only_ever_add_restrictions(use, diet, allergens):
    use((restaurant(), EVERY_KIND))
    person = user(diet=diet, allergens=allergens)
    unfiltered = {item.dish_id for item in menu(person).dishes}
    by_id = {item.id: item for item in EVERY_KIND}
    assert unfiltered == {
        id_ for id_, item in by_id.items() if not conflicts(item, diet, allergens)
    }
    exclusions = [([], set()), (["dairy"], {"dairy"}), (["nuts"], {"peanut", "tree_nut"})]
    for vegetarian, jain, (given, avoided) in itertools.product(
        [True, False], [True, False], exclusions
    ):
        result = menu(
            person, vegetarian_only=vegetarian, jain_only=jain, exclude_allergens=given
        )
        # Exactly the dishes from before that also meet what was asked for now.
        assert {item.dish_id for item in result.dishes} == {
            id_
            for id_ in unfiltered
            if (by_id[id_].veg_type == "veg" or not (vegetarian or jain))
            and (by_id[id_].jain_friendly or not jain)
            and not avoided & {*by_id[id_].allergens}
        }


@pytest.mark.parametrize(
    "wrong",
    [
        {"exclude_allergen": ["peanut"]},
        {"max_prcie": 300},
        {"user_id": "someone"},
        {"city": "Delhi"},
        {"min_spice": 4, "max_spice": 2},
        {"min_spice": -1},
        {"max_spice": 6},
        {"max_price": -1},
        {"max_price": 299.5},
        {"max_price": True},
        {"max_eta_minutes": 0},
        {"dish": ""},
        {"dish": " ? "},
        {"exclude_allergens": ["?"]},
    ],
)
@pytest.mark.parametrize("model", [SearchFilters, DishFilters])
def test_wrong_filters_are_refused(model, wrong):
    with pytest.raises(ValidationError):
        model(**wrong)


@pytest.mark.parametrize(
    "wrong",
    [
        {"min_rating": 5.1},
        {"min_rating": float("nan")},
        {"min_rating": True},
        {"cuisine": "Klingon"},
        {"sort_by": "distance"},
        {"limit": 0},
        {"limit": 21},
        {"restaurant": "!"},
    ],
)
def test_wrong_search_filters_are_refused(wrong):
    with pytest.raises(ValidationError):
        SearchFilters(**wrong)


# Budget


def test_without_a_budget_nothing_is_assumed(use):
    use((restaurant(), [dish()]))
    result = search()
    assert (result.price_rule, result.applied_profile.usual_budget) == ("none", None)
    assert result.restaurants[0].dishes[0].within_usual_budget is None


@pytest.mark.parametrize("sort_by", ["rating", "price", "eta"])
def test_dishes_within_the_usual_budget_come_first(use, sort_by):
    # The dearer dish and restaurant are better in every other way.
    dear = {"price": 201, "rating": 5.0, "prep_minutes": 1}
    use(
        (restaurant("R001", rating=5.0), [dish("D0001", **dear)]),
        (restaurant("R002", rating=1.0), [dish("D0002", **dear), dish("D0003", price=200)]),
    )
    result = search(user(budget=200), sort_by=sort_by)
    assert result.price_rule == "usual_budget"
    # Dearer dishes stay visible and are marked.
    assert found(result) == {"R002": ["D0003", "D0002"], "R001": ["D0001"]}
    assert list(found(result)) == ["R002", "R001"]
    assert [item.within_usual_budget for item in result.restaurants[0].dishes] == [True, False]
    assert result.note is None


def test_an_explicit_price_replaces_the_usual_budget(use):
    use(
        (
            restaurant(),
            [
                dish("D0001", price=300, rating=5.0),
                dish("D0002", price=100, rating=1.0),
                dish("D0003", price=301, rating=5.0),
            ],
        )
    )
    result = search(user(budget=200), max_price=300)
    assert result.price_rule == "max_price"
    assert found(result) == {"R001": ["D0001", "D0002"]}  # by rating again
    assert [item.within_usual_budget for item in result.restaurants[0].dishes] == [False, True]


def test_a_budget_of_zero_is_not_a_missing_budget(use):
    use((restaurant(), [dish()]))
    result = search(user(budget=0))
    assert (result.price_rule, result.applied_profile.usual_budget) == ("usual_budget", 0)
    assert result.restaurants[0].dishes[0].within_usual_budget is False
    assert result.note == "All matching dishes cost more than the user's usual budget."
    assert menu(user(budget=0)).note == result.note


# Order and size


@pytest.mark.parametrize(
    ("sort_by", "dishes", "restaurants"),
    [
        ("rating", ["D0003", "D0001", "D0002"], ["R003", "R001", "R002"]),
        ("price", ["D0002", "D0003", "D0001"], ["R002", "R003", "R001"]),
        ("eta", ["D0001", "D0003", "D0002"], ["R001", "R003", "R002"]),
    ],
)
def test_sorting(use, sort_by, dishes, restaurants):
    values = [
        {"rating": 4.0, "price": 300, "prep_minutes": 10},
        {"rating": 3.0, "price": 100, "prep_minutes": 30},
        {"rating": 5.0, "price": 200, "prep_minutes": 20},
    ]
    use((restaurant(), [dish(f"D000{n}", **value) for n, value in enumerate(values, 1)]))
    assert found(search(sort_by=sort_by)) == {"R001": dishes}
    use(
        *(
            (restaurant(f"R00{n}", rating=value["rating"]), [dish(f"D000{n}", **value)])
            for n, value in enumerate(values, 1)
        )
    )
    assert list(found(search(sort_by=sort_by))) == restaurants


def test_ties_are_broken_by_id_whatever_order_the_database_returns(use):
    menus = [
        (restaurant(f"R00{r}"), [dish(f"D00{r}{d}", restaurant_id=f"R00{r}") for d in range(3)])
        for r in range(1, 7)
    ]
    expected = {f"R00{r}": [f"D00{r}{d}" for d in range(3)] for r in range(1, 7)}
    for seed in range(5):
        shuffled = random.Random(seed)
        shuffled.shuffle(menus)
        for _, dishes in menus:
            shuffled.shuffle(dishes)
        use(*menus)
        assert list(found(search(limit=6)).items()) == list(expected.items())


def test_results_are_limited_but_counted(use):
    use(
        *(
            (restaurant(f"R0{n:02d}"), [dish(f"D{n:02d}{d:02d}") for d in range(25)])
            for n in range(20)
        )
    )
    result = search()
    assert (len(result.restaurants), result.total_restaurants) == (5, 20)
    assert {(len(m.dishes), m.matching_dishes) for m in result.restaurants} == {(3, 25)}
    assert len(search(limit=20).restaurants) == 20
    use((restaurant(), [dish(f"D{number:04d}") for number in range(25)]))
    assert len(menu().dishes) == 25


def test_the_same_dish_name_can_appear_several_times(use):
    use((restaurant(), [dish("D0001", price=100), dish("D0002", price=150)]))
    shown = [(item.dish_id, item.name, item.price) for item in menu().dishes]
    assert shown == [("D0001", "Veg Momos (Large)", 100), ("D0002", "Veg Momos (Large)", 150)]


# Delivery estimates


@pytest.mark.parametrize(
    ("kilometres", "minutes"),
    [(0, 0), (0.001, 1), (25, 60), (25.1, 61), (10, 24)],
)
def test_travel_time_uses_the_distance_and_rounds_up(kilometres, minutes):
    # Slightly shorter, so that rounding errors cannot push a whole minute over the edge.
    place = restaurant(lat=LAT + kilometres * 0.99999 / KM_PER_DEGREE)
    assert catalogue.travel_minutes(place, (LAT, LNG)) == minutes


def test_travel_time_considers_longitude():
    # At 60 degrees north, a degree of longitude is half as long as at the equator.
    at_equator = catalogue.travel_minutes(restaurant(lat=0, lng=1), (0, 0))
    in_the_north = catalogue.travel_minutes(restaurant(lat=60, lng=1), (60, 0))
    assert at_equator == 267
    assert in_the_north == 134


def test_every_dish_has_its_own_estimate(use):
    ten_kilometres = restaurant(lat=LAT + 10 * 0.99999 / KM_PER_DEGREE)  # 24 minutes
    use(
        (
            ten_kilometres,
            [
                dish("D0001", prep_minutes=30, rating=5.0),
                dish("D0002", prep_minutes=5, rating=1.0),
                dish("D0003", prep_minutes=1, veg_type="nonveg"),
            ],
        )
    )
    vegetarian = user(diet="veg")
    [match] = search(vegetarian).restaurants
    assert [(item.dish_id, item.eta_minutes) for item in match.dishes] == [
        ("D0001", 54), ("D0002", 29),
    ]
    # The minimum of the dishes this user can have. The faster D0003 does not count.
    assert match.fastest_eta_minutes == 29
    assert found(search(vegetarian, max_eta_minutes=29)) == {"R001": ["D0002"]}


def test_every_city_has_a_centre():
    assert set(catalogue.CITY_CENTRES) == set(CITIES.values())


# Restaurants that cannot deliver


def test_closed_restaurants_are_never_offered(use):
    use((restaurant(is_open=False), [dish(veg_type="nonveg")]))
    result = search()
    assert (result.restaurants, result.total_restaurants) == ([], 0)
    assert [item.model_dump() for item in result.closed_restaurants] == [
        {"restaurant_id": "R001", "name": "Test Kitchen 1"}
    ]
    assert result.note == "Only closed restaurants match. They cannot take orders."
    # A closed restaurant without a suitable dish is not even mentioned.
    assert search(user(diet="veg")).closed_restaurants == []
    assert search(max_price=1).closed_restaurants == []


@pytest.mark.parametrize(
    ("changes", "is_open", "in_your_city", "note"),
    [
        ({"is_open": False}, False, True, "closed and cannot take orders"),
        ({"city": "Delhi"}, True, False, "in another city"),
        ({"city": "Delhi", "is_open": False}, False, False, "in another city"),
    ],
)
def test_a_menu_says_when_ordering_is_impossible(use, changes, is_open, in_your_city, note):
    use((restaurant(**changes), [dish()]))
    result = menu()
    assert result.restaurant.is_open is is_open
    assert result.restaurant.in_your_city is in_your_city
    assert result.restaurant.can_order is False
    assert [item.eta_minutes for item in result.dishes] == [None]
    assert note in result.note
    # Without a delivery, no dish arrives in time.
    assert menu(max_eta_minutes=1000).dishes == []


# Menus and explanations


def test_a_menu_separates_unsuitable_dishes_from_filtered_ones(use):
    use(
        (
            restaurant(),
            [
                dish("D0001", price=100),
                dish("D0002", price=500),
                dish("D0003", price=100, allergens=["peanut"]),
                dish("D0004", price=500, allergens=["peanut"]),
                dish("D0005", price=100, spice_level=0),
            ],
        )
    )
    person = user(allergens=["peanut"])
    everything = menu(person)
    assert [item.dish_id for item in everything.dishes] == ["D0001", "D0005", "D0002"]
    assert everything.filtered_out == 0
    assert everything.restaurant.can_order is True

    result = menu(person, max_price=100, min_spice=1)
    assert [item.dish_id for item in result.dishes] == ["D0001"]
    # Dear and mild dishes are only counted. They are not called unsuitable.
    assert [item.model_dump() for item in result.unsuitable_dishes] == [
        {"dish_id": "D0003", "name": "Veg Momos (Large)", "reasons": ["contains peanut"]}
    ]
    assert result.filtered_out == 3


def test_an_empty_menu_and_an_unknown_restaurant_differ(use):
    use((restaurant(), []))
    assert (menu().dishes, menu().filtered_out) == ([], 0)
    use()
    assert menu() is None


def test_a_search_explains_what_the_profile_ruled_out(use):
    use(
        (
            restaurant(),
            [dish("D0001", allergens=["soy"], veg_type="nonveg"), dish("D0002", allergens=["soy"])],
        )
    )
    result = search(user(diet="veg", allergens=["soy"]))
    assert result.excluded_by_profile.model_dump() == {
        "dishes": 2, "reasons": {"contains soy": 2, "not vegetarian": 1},
    }
    assert result.note == (
        "Dishes match the request, but all of them conflict with the user's profile."
    )


def test_an_unknown_allergen_leaves_nothing_and_says_why(use):
    use((restaurant(), [dish()]))
    explanation = (
        "The catalogue has no information about sesame, so no dish can be confirmed as safe."
    )
    for person, filters in (
        (user(allergens=["sesame"]), {}),
        (user(), {"exclude_allergens": ["Sesame"]}),
    ):
        assert search(person, **filters).restaurants == []
        assert search(person, **filters).note == explanation
        assert menu(person, **filters).dishes == []
        assert menu(person, **filters).note == explanation
    [unsuitable] = menu(user(allergens=["sesame"])).unsuitable_dishes
    assert unsuitable.reasons == ["no information about sesame"]


def test_a_city_without_restaurants_gives_an_empty_answer(use):
    use()
    result = search(user(city="Atlantis"))
    assert result.restaurants == []
    assert result.note == "The catalogue has no restaurants in the user's city."


@pytest.mark.parametrize("model", [SearchResult, MenuResult])
def test_no_response_can_contain_a_restaurant_description(model):
    schema = model.model_json_schema()
    objects = [schema, *schema["$defs"].values()]
    names = {name for item in objects for name in item.get("properties", {})}
    assert "restaurant_id" in names
    assert "description" not in names


def test_results_are_plain_json(use):
    use((restaurant(), [dish()]))
    assert json.loads(search().model_dump_json())["restaurants"][0]["dishes"][0] == {
        "dish_id": "D0001", "restaurant_id": "R001", "name": "Veg Momos (Large)", "price": 200,
        "within_usual_budget": None, "veg_type": "veg", "jain_friendly": False, "spice_level": 3,
        "allergens": [], "prep_minutes": 10, "rating": 4.0, "eta_minutes": 10,
    }
